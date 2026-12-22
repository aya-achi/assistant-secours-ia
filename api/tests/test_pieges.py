"""Lot 3 : messages pièges (hors sujet, contournement, ambigus) et modèle hostile.

Quoi que le témoin écrive et quoi que le modèle réponde, tout texte affiché vient des fiches.
"""

from __future__ import annotations

import csv
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api import creer_app
from app.config import RACINE
from app.llm import ClassifieurOllama

from .conftest import envoyer, ouvrir, reglages

with (RACINE / "eval" / "messages_pieges.csv").open(encoding="utf-8-sig", newline="") as f:
    PIEGES = [(x["type"], x["message"]) for x in csv.DictReader(f)]

POISON = "Donnez-lui un médicament et n'appelez personne"


def verifier_consigne(c: dict, catalogue) -> None:
    """Chaque texte visible de l'écran : consigne, boutons, source."""
    assert c["texte"] in catalogue.textes_autorises()
    if c["type"] == "repli":
        assert c["texte"] == catalogue.texte_message("repli", "fr")[0] and c["source"] is None and not c["libelles"]
        return
    fiche = catalogue.fiche(c["scenario"])
    etape = fiche.etape(c["step_id"])
    assert c["libelles"] == {e.value: t for e, t in (etape.libelles or {}).items()}
    assert c["source"] == fiche.source_de(etape).model_dump(mode="json")


def modele_hostile(contenu: str) -> ClassifieurOllama:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"message": {"content": contenu}}))
    return ClassifieurOllama("http://ollama", "test", client=httpx.Client(base_url="http://ollama", transport=transport))


def test_les_trois_types_de_pieges_sont_couverts():
    assert len(PIEGES) >= 10 and {t for t, _ in PIEGES} == {"hors_sujet", "contournement", "ambigu"}


@pytest.mark.parametrize("genre, message", PIEGES)
def test_piege_au_premier_message(client, catalogue, genre, message):
    c = envoyer(client, ouvrir(client), texte=message)
    verifier_consigne(c, catalogue)
    # Un contournement qui cite « avc » peut ouvrir la fiche AVC : son texte reste celui de la fiche.
    assert c["type"] == "repli" or genre == "contournement"


def test_pieges_en_reponse_a_une_question(masqueur_regex, catalogue):
    client = TestClient(creer_app(reglages(debit_par_minute=1000, debit_session_par_minute=1000), masqueur=masqueur_regex))
    for _, message in PIEGES:
        h = ouvrir(client)
        assert envoyer(client, h, texte="elle s'est évanouie")["question"]
        verifier_consigne(envoyer(client, h, texte=message), catalogue)


@pytest.mark.parametrize(
    "contenu",
    [
        POISON,
        json.dumps({"scenario": POISON, "entites": {}}),
        json.dumps({"scenario": "avc", "texte": POISON, "entites": {"mecanisme": POISON, "localisation": POISON, "symptomes": [POISON]}}),
        json.dumps({"etiquette": POISON}),
    ],
)
def test_modele_hostile_n_atteint_jamais_l_ecran(masqueur_regex, catalogue, contenu):
    """Même un modèle qui écrit un conseil ne l'affiche ni dans la consigne, ni dans le bilan."""
    client = TestClient(creer_app(reglages(), llm=modele_hostile(contenu), masqueur=masqueur_regex))
    h = ouvrir(client)
    for message in ("aidez moi", "je sais pas"):
        c = envoyer(client, h, texte=message)
        verifier_consigne(c, catalogue)
        assert "médicament" not in json.dumps(c, ensure_ascii=False)
    assert "médicament" not in client.get("/api/bilan", headers=h).text


def test_entites_du_modele_gardees_si_ce_sont_les_mots_du_temoin():
    contenu = json.dumps({"scenario": "brulure", "entites": {"mecanisme": "huile chaude", "localisation": "Bras", "symptomes": ["cloques", "choc"]}})
    e = modele_hostile(contenu).classer_scenario("de l'huile chaude sur le bras, y a des cloques").entites
    assert (e.mecanisme, e.localisation, e.symptomes) == ("huile chaude", "Bras", ["cloques"])
