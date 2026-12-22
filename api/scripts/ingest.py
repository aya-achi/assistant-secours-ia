"""Ingestion des fiches YAML dans Qdrant.

À relancer après chaque modification d'une fiche :
    docker compose exec api python scripts/ingest.py
En local (Qdrant en mémoire, embeddings simulés), le script sert de vérification :
    python scripts/ingest.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.fiches import Catalogue  # noqa: E402
from app.similarite import IndexExemples, charger_exemples  # noqa: E402
from app.store import EmbeddeurOllama, EmbeddeurSimule, StoreFiches, creer_client  # noqa: E402


def main() -> int:
    settings = Settings()
    catalogue = Catalogue.charger(settings.fiches_dir)
    embeddeur = (
        EmbeddeurSimule()
        if settings.llm_mode == "simule"
        else EmbeddeurOllama(settings.ollama_url, settings.embed_model, timeout=300)
    )
    store = StoreFiches(creer_client(settings.qdrant_url), embeddeur)
    n = store.ingerer(catalogue)
    n_exemples = IndexExemples(store.client, embeddeur).ingerer(charger_exemples(settings.fiches_dir))

    print(f"Qdrant : {settings.qdrant_url}   embeddings : {settings.llm_mode}")
    print(f"{n} points ingérés (un par étape et par langue remplie), {n_exemples} phrases d'exemple\n")
    for fiche in catalogue.fiches.values():
        langues = sorted({lang.value for e in fiche.steps for lang, t in e.texte.items() if t.strip()})
        print(f"  {fiche.id.value:<18} v{fiche.version}  {fiche.status:<10} {len(fiche.steps)} étapes  langues : {', '.join(langues)}")

    # Contrôle : chaque étape se relit à l'identique par filtre exact.
    erreurs = 0
    for p in catalogue.points():
        lu = store.etape(p["scenario"], p["step_id"], p["lang"])
        if lu is None or lu["texte"] != p["texte"]:
            erreurs += 1
            print(f"  ERREUR relecture {p['scenario']}/{p['step_id']}/{p['lang']}")
    non_valides = [f.id.value for f in catalogue.fiches.values() if f.status != "VALIDE"]
    print(f"\nRelecture exacte : {'OK' if not erreurs else f'{erreurs} erreur(s)'}")
    if non_valides:
        print(f"ATTENTION : fiches NON_VALIDE (à relire et valider par l'équipe) : {', '.join(non_valides)}")
    return 1 if erreurs else 0


if __name__ == "__main__":
    raise SystemExit(main())
