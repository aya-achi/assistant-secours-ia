"""Point d'entrée : API FastAPI + agent LangGraph + garde-fous.

Docker : uvicorn main:app (variables lues dans .env via docker-compose.yml)
Local  : voir demo_locale.ps1 à la racine du dépôt (LLM_MODE=simule, PWA servie par l'API)
"""

from app.api import creer_app

app = creer_app()
