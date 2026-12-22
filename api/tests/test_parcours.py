"""Parcours de l'arrêt cardiaque de bout en bout, repli 141, sortie LLM invalide."""

from __future__ import annotations

import httpx
import pytest

from app.api import creer_app
from app.llm import ClassifieurOllama, ClassifieurSimule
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
    # Elle respire : la suite vient de la fiche inconscience.
    c = envoyer(client, h, etiquette="RESPIRE")
    assert (c["scenario"], c["step_id"]) == ("inconscience", "colonne")
    assert c["texte"] == texte_fiche(catalogue, "colonne", "inconscience")
    c = envoyer(client, h, etiquette="NON")
    assert c["step_id"] == "tourner_cote"
    c, _ = jusqu_a_question(client, h, c)
    c = envoyer(client, h, etiquette="RESPIRE")
    assert c["step_id"] == "surveiller" and c["fin"] and c["reponses"] == []
    situation = client.get("/api/bilan", headers=h).json()["champs"]["situation"]
    assert situation.startswith("inconscience") and "au départ : arrêt cardiaque" in situation


def test_branche_conscient(client, catalogue):
    h = ouvrir(client)
    jusqu_a_question(client, h, envoyer(client, h, texte=PREMIER_MESSAGE))
    c = envoyer(client, h, etiquette="OUI")
    assert c["type"] == "repli" and c["fin"]  # cas absent des sources BLS : 141
    assert client.get("/api/bilan", headers=h).json()["champs"]["conscience"] == "oui"


def test_parcours_etouffement(client, catalogue):
    fiche = catalogue.fiche("etouffement")
    h = ouvrir(client)
    c = envoyer(client, h, texte="il s'étouffe avec un morceau de viande")
    assert c["scenario"] == "etouffement" and c["step_id"] == fiche.premiere_etape
    c, _ = jusqu_a_question(client, h, c)
    assert c["question"]
    c, vus = jusqu_a_question(client, h, envoyer(client, h, etiquette="NON"))
    assert c["step_id"] == "ne_reagit_plus" and all(texte_fiche(catalogue, s, "etouffement") for s in vus)
    c = envoyer(client, h, etiquette="NON")
    assert (c["scenario"], c["step_id"]) == ("arret_cardiaque", "envoyer_dae")


@pytest.mark.parametrize(
    "message, scenario",
    [
        ("il est tombé, il respire plus", "arret_cardiaque"),
        ("elle s'étrangle avec une arête", "etouffement"),
        ("il pisse le sang de la jambe", "hemorragie_externe"),
        ("il s'est brûlé avec l'huile chaude", "brulure"),
        ("ma mère est tombée dans les pommes", "inconscience"),
        ("elle s'est évanouie", "inconscience"),
        ("son visage est tout de travers et il parle mal", "avc"),
    ],
)
def test_les_six_scenarios_ouvrent_leur_fiche(client, catalogue, message, scenario):
    c = envoyer(client, ouvrir(client), texte=message)
    assert (c["type"], c["scenario"]) == ("consigne", scenario)
    assert c["texte"] == texte_fiche(catalogue, catalogue.fiche(scenario).premiere_etape, scenario)


@pytest.mark.parametrize(
    "message, boutons, attendu",
    [
        ("il saigne beaucoup de la jambe", ["SAIGNE", "NON"], ("inconscience", "voies_aeriennes")),
        ("il saigne beaucoup de la jambe", ["NON", "OUI"], ("hemorragie_externe", "confort")),
        ("il parle mal, visage paralysé", ["NON"], ("inconscience", "voies_aeriennes")),
        ("elle s'est évanouie", ["NON", "NE_RESPIRE_PAS"], ("arret_cardiaque", "envoyer_dae")),
        ("elle s'est évanouie", ["OUI"], (None, "repli")),
    ],
)
def test_passages_entre_fiches(client, message, boutons, attendu):
    h = ouvrir(client)
    c = envoyer(client, h, texte=message)
    for bouton in boutons:
        c, _ = jusqu_a_question(client, h, c)
        c = envoyer(client, h, etiquette=bouton)
    assert c["step_id"] == attendu[1] and (attendu[0] is None or c["scenario"] == attendu[0])


def test_toute_etape_mene_a_une_fin_ou_au_141(catalogue):
    """Aucune boucle, aucune impasse : chaque chemin des 6 fiches se termine."""
    def explorer(scenario, step_id, chemin):
        assert (scenario, step_id) not in chemin, f"boucle : {chemin}"
        etape = catalogue.fiche(scenario).etape(step_id)
        for cible in [*(etape.reponses or {}).values(), etape.next]:
            if cible and cible != "repli":
                explorer(*catalogue.resoudre(scenario, cible), chemin | {(scenario, step_id)})

    assert len(catalogue.fiches) == 6
    for fiche in catalogue.fiches.values():
        explorer(fiche.id.value, fiche.premiere_etape, frozenset())


def test_saigne_plus_n_est_pas_saigne():
    attendues = [Etiquette.SAIGNE, Etiquette.NON]
    assert ClassifieurSimule().classer_reponse("ça saigne plus", attendues) is Etiquette.NON
    assert ClassifieurSimule().classer_reponse("ça saigne encore", attendues) is Etiquette.SAIGNE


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


def test_scenario_reconnu_sans_fiche_donne_le_repli(client, app):
    del app.state.catalogue.fiches[Scenario.BRULURE]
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
    resultat = llm.classer_scenario("il a fait une chute")
    assert resultat.scenario is Scenario.ARRET_CARDIAQUE and resultat.entites.mecanisme == "chute"
    assert faux_ollama('{"etiquette": "OUI"}').classer_reponse("oui", [Etiquette.OUI, Etiquette.NON]) is Etiquette.OUI


def test_llm_invalide_via_api_donne_le_repli_sans_erreur(masqueur_regex, catalogue):
    from fastapi.testclient import TestClient

    client = TestClient(creer_app(reglages(), llm=faux_ollama("{{{ cassé"), masqueur=masqueur_regex))
    h = ouvrir(client)
    c = envoyer(client, h, texte=PREMIER_MESSAGE)
    assert c["type"] == "repli" and c["texte"] == catalogue.texte_message("repli", "fr")[0]
