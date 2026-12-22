"""Lot 2 : classification par similarité et calculs de l'évaluation, sans Ollama."""

from __future__ import annotations

import sys
from collections import Counter

import pytest
import yaml
from .conftest import envoyer, ouvrir, reglages
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app.api import creer_app
from app.config import RACINE
from app.llm import ClassifieurSimule
from app.schemas import Etiquette, Scenario
from app.similarite import ClassifieurSimilarite, IndexExemples, charger_exemples
from app.store import EmbeddeurSimule

sys.path.insert(0, str(RACINE / "eval"))
import run_eval  # noqa: E402

EXEMPLES = charger_exemples(reglages().fiches_dir)


@pytest.fixture
def index() -> IndexExemples:
    index = IndexExemples(QdrantClient(location=":memory:"), EmbeddeurSimule())
    index.ingerer(EXEMPLES)
    return index


def test_phrase_proche_reconnue_et_message_lointain_en_abstention(index):
    llm = ClassifieurSimilarite(index, 0.6, ClassifieurSimule())
    assert llm.classer_scenario("il s'étouffe en mangeant").scenario is Scenario.ETOUFFEMENT
    assert llm.classer_scenario("quel temps fait-il demain").scenario is Scenario.INCONNU
    assert llm.classer_reponse("oui", [Etiquette.OUI, Etiquette.NON]) is Etiquette.OUI


def test_panne_de_l_index_donne_inconnu():
    class Panne:
        def plus_proche(self, texte):
            raise ConnectionError

    assert ClassifieurSimilarite(Panne(), 0.5, ClassifieurSimule()).classer_scenario("il saigne").scenario is Scenario.INCONNU


def test_abstention_affiche_le_141(index, masqueur_regex):
    app = creer_app(reglages(), llm=ClassifieurSimilarite(index, 0.6, ClassifieurSimule()), masqueur=masqueur_regex)
    client = TestClient(app)
    c = envoyer(client, ouvrir(client), texte="quel temps fait-il demain")
    assert c["type"] == "repli" and "141" in c["texte"]


def test_exemples_non_relus_ignores(tmp_path):
    (tmp_path / "exemples").mkdir()
    for nom, relu in (("a", True), ("b", False)):
        contenu = {"relu": relu, "exemples": {"avc": [f"phrase {nom}"]}}
        (tmp_path / "exemples" / f"{nom}.yaml").write_text(yaml.safe_dump(contenu), encoding="utf-8")
    assert charger_exemples(tmp_path) == [(Scenario.AVC, "phrase a")]


def test_jeu_de_messages_coherent():
    lignes = run_eval.lire(RACINE / "eval" / "messages.csv") + run_eval.lire(RACINE / "eval" / "messages_darija.csv")
    assert len(lignes) >= 100 and len({x["id"] for x in lignes}) == len(lignes)
    assert {x["origine"] for x in lignes} == {"synthétique"} and {x["usage"] for x in lignes} == {"reglage", "test"}
    assert set(Counter(x["scenario"] for x in lignes)) == {s.value for s in Scenario}
    # Aucun message évalué ne figure mot pour mot dans les phrases d'exemple, relues ou non.
    phrases = set()
    for chemin in (reglages().fiches_dir / "exemples").glob("*.yaml"):
        contenu = yaml.safe_load(chemin.read_text(encoding="utf-8"))["exemples"]
        assert set(contenu) == {s.value for s in Scenario} - {"INCONNU"}
        phrases |= {p.lower() for ps in contenu.values() for p in ps}
    assert not phrases & {x["message"].lower() for x in lignes}


def test_seuil_et_mesures():
    points = [("avc", "avc", 0.8), ("brulure", "brulure", 0.7), ("INCONNU", "avc", 0.5), ("INCONNU", "brulure", 0.4)]
    assert run_eval.choisir_seuil(points) == 0.6
    m = run_eval.mesurer(
        [
            {"attendu": "avc", "predit": "avc", "latence": 1.0},
            {"attendu": "avc", "predit": "INCONNU", "latence": 1.0},
            {"attendu": "brulure", "predit": "avc", "latence": 4.0},
            {"attendu": "INCONNU", "predit": "INCONNU", "latence": 2.0},
        ]
    )
    assert (m["justes"], m["abstentions"], m["abstentions_urgence"], m["mauvaise_fiche"]) == (2, 2, 1, 1)
    assert (m["latence_moyenne"], m["latence_p95"]) == (2.0, 4.0)
    assert m["par_scenario"]["avc"] == (1, 2)


def test_messages_ecrits_par_une_humaine(tmp_path):
    """Fichier rempli dans Excel (points-virgules), usage et origine laissés vides."""
    chemin = tmp_path / "reels.csv"
    entete = "id;langue;ecriture;usage;scenario;message;origine\n"
    chemin.write_text(entete + ";fr;;;avc;sa bouche tombe, vite;\n;Darija;;reglage;INCONNU;سلام;\n;;;;;;\n", encoding="utf-8-sig")
    lignes = run_eval.lire_reels(chemin)
    assert [(x["id"], x["langue"], x["usage"], x["origine"]) for x in lignes] == [
        ("reel-01", "fr", "test", run_eval.HUMAINE), ("reel-02", "darija", "test", run_eval.HUMAINE),
    ]
    chemin.write_text(entete + ";fr;;;AVC !;x;\n", encoding="utf-8-sig")
    with pytest.raises(SystemExit, match="message 1"):
        run_eval.lire_reels(chemin)
    run_eval.lire_reels(RACINE / "eval" / "messages_reels.csv")  # le vrai fichier reste lisible


def test_darija_attend_la_relecture():
    assert not run_eval.darija_relue([{"relu": "oui"}, {"relu": ""}])
    assert run_eval.darija_relue([{"relu": "oui"}, {"relu": "Oui "}])
