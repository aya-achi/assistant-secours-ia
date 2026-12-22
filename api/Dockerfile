FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv/api

# Dépendances d'abord : cette couche reste en cache quand seul le code change.
# requirements.txt inclut le modèle spaCy français de Presidio (pas d'Internet au runtime).
COPY requirements.txt .
# Le cache pip survit aux coupures réseau, sans alourdir l'image.
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --timeout 120 --retries 10 -r requirements.txt

COPY . .

# L'API ne tourne pas en root.
RUN useradd --no-create-home --uid 10001 api
USER api

EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
