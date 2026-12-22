"""JWT, limitation de débit, garde-fou d'entrée, fiches, Qdrant, bilan."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import yaml
from fastapi.testclient import TestClient

from app.api import creer_app
from app.bilan import generer_bilan
from app.fiches import Catalogue
from app.schemas import Fiche, Position, Etiquette
from app.store import EmbeddeurSimule, StoreFiches, creer_client

from .conftest import PREMIER_MESSAGE, envoyer, ouvrir, reglages

SECRET = "secret-de-test-" + "x" * 40


# --------------------------------------------------------------------------- JWT


@pytest.mark.parametrize("route", ["/api/bilan", "/api/auth/check"])
def test_routes_protegees_sans_jeton(client, route):
    assert client.get(route).status_code == 401


def test_message_sans_jeton(client):
    assert client.post("/api/message", json={"texte": "il tombe"}).status_code == 401


def test_jetons_refuses(client):
    ouvrir(client)
    maintenant = int(time.time())
    base = {"sub": "x", "iat": maintenant, "exp": maintenant + 60, "iss": "assistant-secours-ia"}
    for jeton in [
        "n'importe quoi",
        jwt.encode(base, "mauvais-secret-" + "y" * 40, algorithm="HS256"),
        jwt.encode({**base, "exp": maintenant - 10}, SECRET, algorithm="HS256"),  # expiré
        jwt.encode(base, SECRET, algorithm="HS256"),  # signé, mais session inconnue
        jwt.encode(base, None, algorithm="none"),  # attaque « alg: none »
    ]:
        assert client.get("/api/bilan", headers={"Authorization": f"Bearer {jeton}"}).status_code == 401


def test_forward_auth_accepte_un_jeton_valide(client):
    assert client.get("/api/auth/check", headers=ouvrir(client)).status_code == 204


def test_routes_publiques(client):
    sante = client.get("/api/health").json()
    assert sante["status"] == "ok" and sante["mode"] == "simule" and sante["fiches_ingerees"]


# --------------------------------------------------------------------------- débit


def test_limitation_debit_session(masqueur_regex):
    client = TestClient(creer_app(reglages(debit_session_par_minute=3), masqueur=masqueur_regex))
    codes = [client.post("/api/session", json={}).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_limitation_debit_routes(masqueur_regex):
    client = TestClient(creer_app(reglages(debit_par_minute=3), masqueur=masqueur_regex))
    h = ouvrir(client)
    codes = [client.get("/api/bilan", headers=h).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_derriere_caddy_le_debit_est_compte_par_forward_auth(masqueur_regex):
    client = TestClient(creer_app(reglages(debit_par_minute=2, derriere_proxy=True), masqueur=masqueur_regex))
    h = ouvrir(client)
    ip_a, ip_b = {**h, "X-Forwarded-For": "10.0.0.1"}, {**h, "X-Forwarded-For": "10.0.0.2"}
    assert [client.get("/api/auth/check", headers=ip_a).status_code for _ in range(3)] == [204, 204, 429]
    assert client.get("/api/auth/check", headers=ip_b).status_code == 204  # autre IP, autre compteur
    assert client.get("/api/bilan", headers=ip_a).status_code == 200  # la route elle-même ne recompte pas


# --------------------------------------------------------------------------- entrées


def test_requetes_invalides(client):
    h = ouvrir(client)
    assert client.post("/api/message", json={}, headers=h).status_code == 422
    assert client.post("/api/message", json={"texte": "   "}, headers=h).status_code == 422
    assert client.post("/api/message", json={"texte": "x" * 501}, headers=h).status_code == 422
    assert client.post("/api/message", json={"etiquette": "PEUT_ETRE"}, headers=h).status_code == 422
    assert client.post("/api/session", json={"gps": {"lat": 200, "lon": 0}}).status_code == 422


@pytest.mark.parametrize(
    "entree, interdit, jeton",
    [
        ("appelez-moi au 06 12 34 56 78", "06 12 34 56 78", "<TELEPHONE>"),
        ("mon numéro +212 612345678", "612345678", "<TELEPHONE>"),
        ("écrivez à karim.b@mail.ma", "karim.b@mail.ma", "<EMAIL>"),
        ("il s'appelle Karim Benali", "Karim Benali", "<PERSONNE>"),
    ],
)
def test_masquage_donnees_personnelles(masqueur_regex, entree, interdit, jeton):
    masque = masqueur_regex.masquer(entree)
    assert interdit not in masque and jeton in masque


def test_donnees_personnelles_absentes_de_l_etat(app, client):
    h = ouvrir(client)
    envoyer(client, h, texte="il s'appelle Karim, il est tombé, il répond pas, rappelez le 0612345678")
    historique = str(app.state.graphe.get_state({"configurable": {"thread_id": _session(h)}}).values)
    assert "Karim" not in historique and "0612345678" not in historique


def _session(entetes: dict) -> str:
    return jwt.decode(entetes["Authorization"][7:], options={"verify_signature": False})["sub"]


def test_presidio_si_installe():
    from app.guardrails import MasqueurPII

    masqueur = MasqueurPII()
    if masqueur.moteur != "presidio":
        pytest.skip("Presidio ou fr_core_news_sm absent : repli regex (testé ailleurs)")
    masque = masqueur.masquer("Mon voisin Jean-Pierre Martin est tombé dans l'escalier")
    assert "Jean-Pierre Martin" not in masque


# --------------------------------------------------------------------------- fiches et Qdrant


def test_fiches_tracables_et_non_validees(catalogue):
    """Chaque étape cite sa source (document + page) et sa phrase originale ; l'équipe valide."""
    for fiche in catalogue.fiches.values():
        assert fiche.status == "NON_VALIDE"
        for etape in fiche.steps:
            assert etape.source is not None and etape.source.document and str(etape.source.page)
            assert etape.texte_source
            assert "999" not in etape.texte["fr"]


@pytest.mark.parametrize(
    "casse, message",
    [
        ({"reponses": {"OUI": "nulle_part", "NON": "respiration"}}, "n'existe pas"),
        ({"reponses": {"INCONNU": "respiration"}}, "interdites"),
        ({"bilan": "taille"}, "bilan inconnu"),
        ({"texte": {"fr": ""}}, "fr est obligatoire"),
        ({"question": False, "reponses": None, "bilan": None}, "soit next"),
    ],
)
def test_fiche_incoherente_refusee(catalogue, casse, message):
    brut = yaml.safe_load((reglages().fiches_dir / "fiches" / "arret_cardiaque.yaml").read_text(encoding="utf-8"))
    next(e for e in brut["steps"] if e.get("question")).update(casse)
    with pytest.raises(ValueError, match=message):
        Fiche.model_validate(brut)


def test_ingestion_un_point_par_etape_et_langue(catalogue):
    store = StoreFiches(creer_client(":memory:"), EmbeddeurSimule())
    n = store.ingerer(catalogue)
    assert n == sum(1 for f in catalogue.fiches.values() for e in f.steps for t in e.texte.values() if t.strip())
    assert store.ingerer(catalogue) == n  # réingestion sans doublon
    point = store.etape("arret_cardiaque", "respiration", "fr")
    assert set(point) >= {"scenario", "step_id", "lang", "texte", "source", "page", "version", "status"}
    assert store.etape("arret_cardiaque", "respiration", "ar") is None  # pas encore traduit


def test_recherche_hybride(catalogue):
    store = StoreFiches(creer_client(":memory:"), EmbeddeurSimule())
    store.ingerer(catalogue)
    resultats = store.recherche_hybride(catalogue.texte_etape("arret_cardiaque", "respiration", "fr"), lang="fr", limite=3)
    assert resultats and resultats[0]["step_id"] == "respiration"


def test_catalogue_refuse_un_lien_vers_une_etape_absente(catalogue):
    fiche = catalogue.fiche("inconscience")
    fiche.etape("respiration").reponses[Etiquette.NE_RESPIRE_PAS] = "arret_cardiaque/nulle_part"
    with pytest.raises(ValueError, match="n'existe pas"):
        Catalogue(catalogue.fiches, catalogue.messages)


def test_catalogue_refuse_un_dossier_vide(tmp_path):
    (tmp_path / "fiches").mkdir()
    with pytest.raises(ValueError):
        Catalogue.charger(tmp_path)


# --------------------------------------------------------------------------- bilan


def test_bilan_template():
    debut = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
    bilan = generer_bilan(
        {"scenario": "arret_cardiaque", "bilan": {"conscience": "NON"}, "entites": {"mecanisme": "chute", "symptomes": ["tombe"]}},
        debut,
        decalage_minutes=60,
        gps=Position(lat=35.7595, lon=-5.834, precision=8),
        maintenant=debut + timedelta(minutes=7),
    )
    assert "Début de l'intervention : 10:00 (14/12/2026), il y a 7 min" in bilan.texte
    assert "Conscience : non" in bilan.texte and "Respiration : non renseigné" in bilan.texte
    assert "35.75950, -5.83400 (précision 8 m)" in bilan.texte


def test_bilan_sans_message(client):
    bilan = client.get("/api/bilan", headers=ouvrir(client)).json()
    assert "Situation : non identifiée" in bilan["texte"] and "Position GPS : non disponible" in bilan["texte"]


def test_pwa_servie_en_mode_local(masqueur_regex):
    client = TestClient(creer_app(reglages(frontend_dir=reglages().fiches_dir.parents[1] / "frontend"), masqueur=masqueur_regex))
    page = client.get("/")
    assert page.status_code == 200 and 'href="tel:141"' in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]
    assert client.get("/api/health").status_code == 200
