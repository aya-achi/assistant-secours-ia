"""Configuration lue dans les variables d'environnement (fichier .env en Docker)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# api/app/config.py -> racine du dépôt
RACINE = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    # Sécurité
    jwt_secret: SecretStr = Field(min_length=32)
    jwt_duree_minutes: int = Field(default=120, ge=5, le=24 * 60)
    debit_par_minute: int = Field(default=60, ge=1)  # par IP, routes protégées
    debit_session_par_minute: int = Field(default=10, ge=1)  # par IP, création de session
    # True derrière Caddy : l'IP client vient de X-Forwarded-For, et le débit des routes
    # protégées est compté une seule fois, dans /api/auth/check (forward_auth).
    derriere_proxy: bool = False

    # Modèles
    # simule : classification par mots-clés et embeddings par hachage, sans Ollama.
    llm_mode: Literal["simule", "ollama"] = "simule"
    llm_model: str = "qwen2.5:7b"
    embed_model: str = "bge-m3"
    # Premier message (mode ollama) : similarite = phrase d'exemple la plus proche, llm = zero-shot.
    # Seuil réglé sur les messages français, langue de l'app : voir la fin de eval/report.md.
    methode_scenario: Literal["similarite", "llm"] = "similarite"
    seuil_similarite: float = Field(default=0.64, ge=0, le=1)
    ollama_url: str = "http://localhost:11434"
    llm_timeout: float = Field(default=30.0, gt=0)

    # Données
    qdrant_url: str = ":memory:"
    fiches_dir: Path = RACINE / "data" / "protocoles"

    # Mode local : l'API sert aussi la PWA (sans Caddy).
    frontend_dir: Path | None = None
