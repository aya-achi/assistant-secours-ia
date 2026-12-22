"""Parcours de l'arrêt cardiaque de bout en bout, repli 141, sortie LLM invalide."""

from __future__ import annotations

import httpx
import pytest

from app.api import creer_app
from app.llm import ClassifieurOllama
from app.schemas import Etiquette, Scenario

from .conftest import PREMIER_MESSAGE, envoyer, jusqu_a_question, ouvrir, reglages


def texte_fiche(catalogue, step_id, scenario="arret_cardiaque"):
    return catalogue.texte_etape(scenario, step_id, "fr")


def test_parcours_complet_par_boutons(client, catalogue):
    h = ouvrir(client, gps={"lat": 35.7595, "lon": -5.834, "precision": 12}, decalage_minutes=60)

    fiche = catalogue.fiche("arret_cardiaque")
    c = envoyer(client, h, texte=PREMIER_MESSAGE)
    assert (c["type"], c["scenario"], c["step_id"]) == ("consigne", "arret_cardiaque", fiche.premiere_etape)
    assert c["status"] == "NON_VALIDE" and c["source"]["organisme"] and c["source"]["document"]
    assert c["page"] == fiche.source_de(fiche.etape(c["step_id"])).page

    c, _ = jusqu_a_question(client, h, c)
    assert c["step_id"] == "conscience" and c["texte"] == texte_fiche(catalogue, "conscience")
    assert c["question"] and set(c["reponses"]) == {"OUI", "NON"}
    assert c["libelles"] == {k.value: v for k, v in fiche.etape("conscience").libelles.items()}

    c, _ = jusqu_a_question(client, h, envoyer(client, h, etiquette="NON"))
    assert c["step_id"] == "respiration" and c["texte"] == texte_fiche(catalogue, "respiration")

    c, vus = jusqu_a_question(client, h, envoyer(client, h, etiquette="NE_RESPIRE_PAS"))
    # Toute la séquence est suivie dans l'ordre de la fiche, chaque texte identique à la fiche.
    attendu, etape = [], fiche.etape(fiche.etape("respiration").reponses[Etiquette.NE_RESPIRE_PAS])
    while True:
        attendu.append(etape.id)
        if etape.fin:
            break
        etape = fiche.etape(etape.next)
    assert vus == attendu and c["fin"]
    assert c["texte"] == texte_fiche(catalogue, attendu[-1])

    bilan = client.get("/api/bilan", headers=h).json()
    assert bilan["champs"]["conscience"] == "non"
    assert bilan["champs"]["respiration"] == "ne respire pas normalement"
    assert bilan["champs"]["mecanisme"] == "chute"
    assert "35.75950, -5.83400" in bilan["texte"]
    assert "arrêt cardiaque" in bilan["texte"]


def test_reponses_en_texte_libre(client, catalogue):
    h = ouvrir(client)
    jusqu_a_question(client, h, envoyer(client, h, texte=PREMIER_MESSAGE))
    c, _ = jusqu_a_question(client, h, envoyer(client, h, texte="non il bouge pas"))
    assert c["step_id"] == "respiration"
    c = envoyer(client, h, texte="il respire pas du tout")
    assert c["step_id"] == catalogue.fiche("arret_cardiaque").etape("respiration").reponses[Etiquette.NE_RESPIRE_PAS]


def test_branche_respire(client, catalogue):
    h = ouvrir(client)
    jusqu_a_question(client, h, envoyer(client, h, texte=PREMIER_MESSAGE))
    jusqu_a_question(client, h, envoyer(client, h, etiquette="NON"))
    c = envoyer(client, h, etiquette="RESPIRE")
    cible = catalogue.fiche("arret_cardiaque").etape("respiration").reponses[Etiquette.RESPIRE]
    assert c["step_id"] == cible and c["fin"] and c["reponses"] == []


def test_branche_conscient(client, catalogue):
    h = ouvrir(client)
    jusqu_a_question(client, h, envoyer(client, h, texte=PREMIER_MESSAGE))
    c = envoyer(client, h, etiquette="OUI")
    assert c["step_id"] == catalogue.fiche("arret_cardiaque").etape("conscience").reponses[Etiquette.OUI]
    assert client.get("/api/bilan", headers=h).json()["champs"]["conscience"] == "oui"


def test_parcours_etouffement(client, catalogue):
    fiche = catalogue.fiche("etouffement")
    h = ouvrir(client)
    c = envoyer(client, h, texte="il s'étouffe avec un morceau de viande")
    assert c["scenario"] == "etouffement" and c["step_id"] == fiche.premiere_etape
    c, _ = jusqu_a_question(client, h, c)
    assert c["question"]
    c, vus = jusqu_a_question(client, h, envoyer(client, h, etiquette="NON"))
    assert c["fin"] and all(texte_fiche(catalogue, s, "etouffement") for s in vus)


def test_repli_141_premier_message_incompris(client, catalogue):
    h = ouvrir(client)
    c = envoyer(client, h, texte="bonjour ça va")
    assert c["type"] == "repli" and c["fin"]
    assert c["texte"] == catalogue.texte_message("repli", "fr")[0]


def test_repli_141_reponse_inconnue_en_cours(client, catalogue):
    h = ouvrir(client)
    jusqu_a_question(client, h, envoyer(client, h, texte=PREMIER_MESSAGE))
    c = envoyer(client, h, texte="euh je sais pas trop quoi dire")
    assert c["type"] == "repli"
    # Le repli est définitif pour la session : la suite renvoie toujours au 141.
    assert envoyer(client, h, etiquette="OUI")["type"] == "repli"


def test_repli_bouton_non_prevu_par_l_etape(client):
    h = ouvrir(client)
    jusqu_a_question(client, h, envoyer(client, h, texte=PREMIER_MESSAGE))
    assert envoyer(client, h, etiquette="SAIGNE")["type"] == "repli"


def test_scenario_reconnu_sans_fiche_donne_le_repli(client):
    h = ouvrir(client)
    c = envoyer(client, h, texte="il s'est brûlé avec l'huile chaude")
    assert c["type"] == "repli" and c["scenario"] == "brulure"
    assert "brûlure" in client.get("/api/bilan", headers=h).json()["texte"]


def test_langue_non_traduite_affiche_le_francais(client, catalogue):
    h = ouvrir(client, lang="ar")
    c = envoyer(client, h, texte=PREMIER_MESSAGE)
    assert c["lang"] == "fr" and c["texte"] == texte_fiche(catalogue, c["step_id"])


# --------------------------------------------------------------------------- LLM invalide


def faux_ollama(contenu: str | None = None, statut: int = 200) -> ClassifieurOllama:
    def repondre(requete: httpx.Request) -> httpx.Response:
        if contenu is None:
            raise httpx.ConnectError("Ollama injoignable")
        return httpx.Response(statut, json={"message": {"content": contenu}})

    return ClassifieurOllama("http://ollama", "test", client=httpx.Client(base_url="http://ollama", transport=httpx.MockTransport(repondre)))


@pytest.mark.parametrize(
    "contenu, statut",
    [
        ("ceci n'est pas du JSON", 200),
        ('{"scenario": "crise_de_foie"}', 200),  # hors énumération
        ('{"scenario": "arret_cardiaque", "entites": "pas un objet"}', 200),
        ("", 200),
        ('{"scenario": "arret_cardiaque"}', 500),
        (None, 200),  # réseau coupé
    ],
)
def test_sortie_llm_invalide_scenario(contenu, statut):
    assert faux_ollama(contenu, statut).classer_scenario("il tombe").scenario is Scenario.INCONNU


@pytest.mark.parametrize(
    "contenu",
    ['{"etiquette": "PEUT_ETRE"}', '{"etiquette": 3}', "[]", "{}", '{"etiquette": "SAIGNE"}'],  # SAIGNE : non attendue
)
def test_sortie_llm_invalide_reponse(contenu):
    llm = faux_ollama(contenu)
    assert llm.classer_reponse("euh", [Etiquette.OUI, Etiquette.NON]) is Etiquette.INCONNU


def test_sortie_llm_valide_est_acceptee():
    llm = faux_ollama('{"scenario": "arret_cardiaque", "entites": {"mecanisme": "chute", "localisation": null, "symptomes": []}}')
    resultat = llm.classer_scenario("il tombe")
    assert resultat.scenario is Scenario.ARRET_CARDIAQUE and resultat.entites.mecanisme == "chute"
    assert faux_ollama('{"etiquette": "OUI"}').classer_reponse("oui", [Etiquette.OUI, Etiquette.NON]) is Etiquette.OUI


def test_llm_invalide_via_api_donne_le_repli_sans_erreur(masqueur_regex, catalogue):
    from fastapi.testclient import TestClient

    client = TestClient(creer_app(reglages(), llm=faux_ollama("{{{ cassé"), masqueur=masqueur_regex))
    h = ouvrir(client)
    c = envoyer(client, h, texte=PREMIER_MESSAGE)
    assert c["type"] == "repli" and c["texte"] == catalogue.texte_message("repli", "fr")[0]
