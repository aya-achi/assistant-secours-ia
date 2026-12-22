"""Tests sans Ollama ni Docker : LLM simulé, Qdrant en mémoire, masquage par regex."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

os.environ.setdefault("JWT_SECRET", "secret-de-test-" + "x" * 40)

from app.api import creer_app  # noqa: E402
from app.config import Settings  # noqa: E402
from app.fiches import Catalogue  # noqa: E402
from app.guardrails import MasqueurPII  # noqa: E402

PREMIER_MESSAGE = "il est tombé, il répond pas"


def reglages(**kw) -> Settings:
    base = {"jwt_secret": "secret-de-test-" + "x" * 40, "llm_mode": "simule", "qdrant_url": ":memory:"}
    return Settings(**{**base, **kw})


@pytest.fixture(scope="session")
def masqueur_regex() -> MasqueurPII:
    return MasqueurPII(utiliser_presidio=False)


@pytest.fixture
def app(masqueur_regex):
    return creer_app(reglages(), masqueur=masqueur_regex)


@pytest.fixture
def client(app) -> TestClient:
    return TestClient(app)


@pytest.fixture
def catalogue() -> Catalogue:
    return Catalogue.charger(reglages().fiches_dir)


def ouvrir(client: TestClient, **corps) -> dict:
    r = client.post("/api/session", json=corps)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['jeton']}"}


def envoyer(client: TestClient, entetes: dict, **corps) -> dict:
    r = client.post("/api/message", json=corps, headers=entetes)
    assert r.status_code == 200, r.text
    return r.json()["consigne"]


def jusqu_a_question(client: TestClient, entetes: dict, c: dict) -> tuple[dict, list[str]]:
    """Clique « Suivant » jusqu'à la prochaine question ou la fin ; renvoie aussi les étapes vues."""
    vus = [c["step_id"]]
    while c["type"] == "consigne" and not c["question"] and not c["fin"]:
        assert c["reponses"] == ["SUIVANT"]
        c = envoyer(client, entetes, etiquette="SUIVANT")
        vus.append(c["step_id"])
    return c, vus
