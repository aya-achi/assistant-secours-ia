"""Qdrant : un point par étape de fiche et par langue.

- Au runtime, une étape est lue par FILTRE EXACT (scenario + step_id + lang) : jamais
  « l'étape la plus proche », pour ne jamais afficher la mauvaise consigne.
- La recherche hybride (vecteur dense bge-m3 + vecteur creux par mots-clés, fusion RRF)
  sert à retrouver une fiche par le sens ou par les mots (administration, vérifications).
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import uuid
import warnings
import zlib
from collections import Counter
from typing import Protocol

import httpx
from qdrant_client import QdrantClient, models

from .fiches import Catalogue

log = logging.getLogger(__name__)

COLLECTION = "fiches"
DIMENSION = 1024  # dimension de bge-m3
_MOTS = re.compile(r"\w+", re.UNICODE)


class Embeddeur(Protocol):
    def dense(self, textes: list[str]) -> list[list[float]]: ...


class EmbeddeurOllama:
    """Vecteurs denses bge-m3 calculés par Ollama (multilingue fr / ar)."""

    def __init__(self, url: str, modele: str, timeout: float = 60.0) -> None:
        self.url, self.modele, self.timeout = url.rstrip("/"), modele, timeout

    def dense(self, textes: list[str]) -> list[list[float]]:
        r = httpx.post(f"{self.url}/api/embed", json={"model": self.modele, "input": textes}, timeout=self.timeout)
        r.raise_for_status()
        return r.json()["embeddings"]


class EmbeddeurSimule:
    """Mode simulé : vecteur déterministe par hachage des mots (pas de sens, juste reproductible)."""

    def dense(self, textes: list[str]) -> list[list[float]]:
        vecteurs = []
        for texte in textes:
            v = [0.0] * DIMENSION
            for mot in _MOTS.findall(texte.lower()):
                h = hashlib.blake2b(mot.encode(), digest_size=8).digest()
                v[int.from_bytes(h[:4], "little") % DIMENSION] += 1.0 if h[4] & 1 else -1.0
            norme = math.sqrt(sum(x * x for x in v)) or 1.0
            vecteurs.append([x / norme for x in v] if any(v) else [1.0] + [0.0] * (DIMENSION - 1))
        return vecteurs


def vecteur_creux(texte: str) -> models.SparseVector:
    """Vecteur creux « sac de mots » : indice = hachage du mot, valeur = nombre d'occurrences.

    Qdrant applique l'IDF (modifier=IDF) : on obtient un score de type BM25 sur les mots exacts.
    """
    compte = Counter(zlib.crc32(m.encode()) & 0x7FFFFFFF for m in _MOTS.findall(texte.lower()))
    indices = sorted(compte)
    return models.SparseVector(indices=indices, values=[float(compte[i]) for i in indices])


def creer_client(url: str) -> QdrantClient:
    return QdrantClient(location=":memory:") if url == ":memory:" else QdrantClient(url=url, timeout=10)


class StoreFiches:
    def __init__(self, client: QdrantClient, embeddeur: Embeddeur, collection: str = COLLECTION) -> None:
        self.client, self.embeddeur, self.collection = client, embeddeur, collection

    # ------------------------------------------------------------------ ingestion
    def est_vide(self) -> bool:
        if not self.client.collection_exists(self.collection):
            return True
        return self.client.count(self.collection, exact=True).count == 0

    def ingerer(self, catalogue: Catalogue) -> int:
        """Recrée la collection à partir des fiches : l'ingestion peut être relancée sans doublon."""
        points = list(catalogue.points())
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection,
            vectors_config={"dense": models.VectorParams(size=DIMENSION, distance=models.Distance.COSINE)},
            sparse_vectors_config={"creux": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        with warnings.catch_warnings():  # le mode mémoire ignore les index : sans conséquence
            warnings.simplefilter("ignore")
            for champ in ("scenario", "step_id", "lang", "status"):
                self.client.create_payload_index(self.collection, champ, models.PayloadSchemaType.KEYWORD)
        denses = self.embeddeur.dense([p["texte"] for p in points])
        self.client.upsert(
            self.collection,
            points=[
                models.PointStruct(
                    id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{p['scenario']}/{p['step_id']}/{p['lang']}")),
                    vector={"dense": dense, "creux": vecteur_creux(p["texte"])},
                    payload=p,
                )
                for p, dense in zip(points, denses, strict=True)
            ],
        )
        log.info("ingestion : %d points dans « %s »", len(points), self.collection)
        return len(points)

    # ------------------------------------------------------------------ runtime
    def etape(self, scenario: str, step_id: str, lang: str) -> dict | None:
        """Lecture exacte d'une étape. Aucun résultat ou plusieurs : None (l'appelant fait le repli)."""
        filtre = models.Filter(
            must=[
                models.FieldCondition(key="scenario", match=models.MatchValue(value=scenario)),
                models.FieldCondition(key="step_id", match=models.MatchValue(value=step_id)),
                models.FieldCondition(key="lang", match=models.MatchValue(value=lang)),
            ]
        )
        points, _ = self.client.scroll(self.collection, scroll_filter=filtre, limit=2, with_payload=True)
        if len(points) != 1:
            if len(points) > 1:
                log.error("plusieurs points pour %s/%s/%s", scenario, step_id, lang)
            return None
        return dict(points[0].payload or {})

    def recherche_hybride(self, texte: str, lang: str | None = None, limite: int = 5) -> list[dict]:
        """Dense + creux, fusionnés par RRF (Reciprocal Rank Fusion)."""
        filtre = (
            models.Filter(must=[models.FieldCondition(key="lang", match=models.MatchValue(value=lang))])
            if lang
            else None
        )
        resultat = self.client.query_points(
            self.collection,
            prefetch=[
                models.Prefetch(query=self.embeddeur.dense([texte])[0], using="dense", limit=20, filter=filtre),
                models.Prefetch(query=vecteur_creux(texte), using="creux", limit=20, filter=filtre),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limite,
            with_payload=True,
        )
        return [dict(p.payload or {}, score=p.score) for p in resultat.points]
