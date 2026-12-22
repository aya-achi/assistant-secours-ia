"""Classer le premier message par similarité avec des phrases d'exemple (bge-m3 + Qdrant).

Le message est comparé à quelques phrases par scénario ; la plus proche donne le scénario.
Sous le seuil de confiance, on s'abstient : INCONNU, donc « Appelez le 141 ».
Les phrases d'exemple servent à reconnaître un scénario, elles ne sont jamais affichées.
"""

from __future__ import annotations

import logging
from pathlib import Path

import yaml
from qdrant_client import QdrantClient, models

from .llm import INCONNU, Classifieur, ClassifieurSimule
from .schemas import ResultatScenario, Scenario
from .store import DIMENSION, Embeddeur

log = logging.getLogger(__name__)

COLLECTION_EXEMPLES = "exemples"


def charger_exemples(dossier: Path) -> list[tuple[Scenario, str]]:
    """Lit exemples/*.yaml. Un fichier marqué « relu: false » est ignoré."""
    exemples: list[tuple[Scenario, str]] = []
    for chemin in sorted((dossier / "exemples").glob("*.yaml")):
        contenu = yaml.safe_load(chemin.read_text(encoding="utf-8"))
        if contenu.get("relu", True) is not True:
            log.info("exemples ignorés (à relire) : %s", chemin.name)
            continue
        for nom, phrases in contenu["exemples"].items():
            exemples += [(Scenario(nom), phrase) for phrase in phrases]
    return exemples


class IndexExemples:
    def __init__(self, client: QdrantClient, embeddeur: Embeddeur, collection: str = COLLECTION_EXEMPLES) -> None:
        self.client, self.embeddeur, self.collection = client, embeddeur, collection

    def est_vide(self) -> bool:
        return not self.client.collection_exists(self.collection) or self.client.count(self.collection, exact=True).count == 0

    def ingerer(self, exemples: list[tuple[Scenario, str]]) -> int:
        """Recrée la collection : l'ingestion peut être relancée sans doublon."""
        vecteurs = self.embeddeur.dense([phrase for _, phrase in exemples])
        if self.client.collection_exists(self.collection):
            self.client.delete_collection(self.collection)
        self.client.create_collection(
            self.collection, vectors_config=models.VectorParams(size=DIMENSION, distance=models.Distance.COSINE)
        )
        self.client.upsert(
            self.collection,
            points=[
                models.PointStruct(id=i, vector=v, payload={"scenario": s.value, "phrase": p})
                for i, ((s, p), v) in enumerate(zip(exemples, vecteurs, strict=True))
            ],
        )
        return len(exemples)

    def plus_proche(self, texte: str) -> tuple[Scenario, float]:
        """Scénario de la phrase d'exemple la plus proche, et sa similarité cosinus."""
        points = self.client.query_points(self.collection, query=self.embeddeur.dense([texte])[0], limit=1).points
        return (Scenario(points[0].payload["scenario"]), points[0].score) if points else (Scenario.INCONNU, 0.0)


class ClassifieurSimilarite:
    """Scénario par similarité ; réponses du témoin en texte libre confiées au classifieur « reponses »."""

    def __init__(self, index: IndexExemples, seuil: float, reponses: Classifieur) -> None:
        self.index, self.seuil = index, seuil
        self.classer_reponse = reponses.classer_reponse
        self._mots_cles = ClassifieurSimule()

    def classer_scenario(self, texte: str) -> ResultatScenario:
        try:
            scenario, score = self.index.plus_proche(texte)
        except Exception as erreur:  # Ollama ou Qdrant indisponible : repli 141
            log.warning("similarité -> INCONNU (%s)", type(erreur).__name__)
            return INCONNU
        if score < self.seuil:
            return INCONNU
        # Entités du bilan : mots-clés déterministes, pas de LLM.
        return ResultatScenario(scenario=scenario, entites=self._mots_cles.classer_scenario(texte).entites)
