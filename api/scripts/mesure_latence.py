"""Mesure de la latence et de la justesse du LLM (objectif du rapport : moins de 3 s par tour).

    docker compose exec api python scripts/mesure_latence.py

1. classification du scénario (premier message), appel direct à Ollama ;
2. classification d'une réponse du témoin, appel direct à Ollama ;
3. tour complet par l'API (Presidio + LLM + LangGraph + Qdrant + contrôle de sortie).
"""

from __future__ import annotations

import statistics
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import Settings  # noqa: E402
from app.fiches import Catalogue  # noqa: E402
from app.llm import ClassifieurOllama  # noqa: E402
from app.schemas import Etiquette, Scenario  # noqa: E402

SCENARIOS = [
    ("il est tombé, il répond pas", Scenario.ARRET_CARDIAQUE),
    ("mon père s'est effondré il respire plus", Scenario.ARRET_CARDIAQUE),
    ("vite quelqu'un est par terre il bouge pas et respire pas", Scenario.ARRET_CARDIAQUE),
    ("mon fils s'étouffe avec un bonbon", Scenario.ETOUFFEMENT),
    ("elle a avalé de travers elle peut plus parler", Scenario.ETOUFFEMENT),
    ("il saigne beaucoup de la jambe", Scenario.HEMORRAGIE_EXTERNE),
    ("il s'est brûlé la main avec de l'eau bouillante", Scenario.BRULURE),
    ("ma mère s'est évanouie mais elle respire", Scenario.INCONSCIENCE),
    ("son visage est tout de travers et il parle mal", Scenario.AVC),
    ("bonjour je voudrais un renseignement", Scenario.INCONNU),
]
# (réponse du témoin, étape de la fiche arret_cardiaque, étiquette attendue)
REPONSES = [
    ("oui", "conscience", Etiquette.OUI),
    ("non il réagit pas du tout", "conscience", Etiquette.NON),
    ("ouais il ouvre les yeux", "conscience", Etiquette.OUI),
    ("elle répond pas", "conscience", Etiquette.NON),
    ("il respire", "respiration", Etiquette.RESPIRE),
    ("non il respire pas", "respiration", Etiquette.NE_RESPIRE_PAS),
    ("il fait des bruits bizarres, il respire à peine", "respiration", Etiquette.NE_RESPIRE_PAS),
    ("je sais pas", "conscience", Etiquette.INCONNU),
]


def question_de(catalogue: Catalogue, step_id: str) -> tuple[list[Etiquette], str]:
    """Même contexte que le graphe : texte fr de l'étape et libellés des boutons."""
    etape = catalogue.fiche("arret_cardiaque").etape(step_id)
    question = etape.texte["fr"]
    if etape.libelles:
        question += " Réponses possibles : " + " ; ".join(f"{e.value} = {l}" for e, l in etape.libelles.items())
    return list(etape.reponses), question


def stats(durees: list[float]) -> str:
    if not durees:
        return "aucune mesure"
    d = sorted(durees)
    p90 = d[min(len(d) - 1, round(0.9 * (len(d) - 1)))]
    return f"médiane {statistics.median(d):.2f} s   p90 {p90:.2f} s   max {d[-1]:.2f} s   (n={len(d)})"


PREMIER = "quelqu'un est par terre, il bouge pas et respire pas"


def main() -> int:
    s = Settings()
    catalogue = Catalogue.charger(s.fiches_dir)
    llm = ClassifieurOllama(s.ollama_url, s.llm_model, timeout=120)
    print(f"Modèle : {s.llm_model}   Ollama : {s.ollama_url}\n")

    seulement_api = "--api" in sys.argv
    t0 = time.perf_counter()
    llm.classer_scenario("préchauffage")
    print(f"Premier appel (chargement du modèle en mémoire) : {time.perf_counter() - t0:.1f} s\n")

    durees, justes = [], 0
    print("1. Scénario (zero-shot + NER)")
    for texte, attendu in ([] if seulement_api else SCENARIOS):
        t0 = time.perf_counter()
        r = llm.classer_scenario(texte)
        durees.append(time.perf_counter() - t0)
        ok = r.scenario is attendu
        justes += ok
        print(f"   {'OK ' if ok else 'ERR'} {durees[-1]:5.2f} s  {r.scenario.value:<18} « {texte} »  {r.entites.model_dump()}")
    print(f"   -> {stats(durees)}   justes : {justes}/{len(SCENARIOS)}\n")

    durees, justes = [], 0
    print("2. Réponse du témoin")
    for texte, step_id, attendu in ([] if seulement_api else REPONSES):
        attendues, question = question_de(catalogue, step_id)
        t0 = time.perf_counter()
        e = llm.classer_reponse(texte, attendues, question=question)
        durees.append(time.perf_counter() - t0)
        ok = e is attendu
        justes += ok
        print(f"   {'OK ' if ok else 'ERR'} {durees[-1]:5.2f} s  {e.value:<15} [{step_id}] « {texte} »")
    print(f"   -> {stats(durees)}   justes : {justes}/{len(REPONSES)}\n")

    print("3. Tour complet par l'API (premier message, bouton Suivant, réponse en texte libre)")
    api = httpx.Client(base_url="http://127.0.0.1:8000", timeout=120)
    fiche = catalogue.fiche("arret_cardiaque")
    cible = fiche.etape("conscience").reponses[Etiquette.NON]
    premiers, boutons, suivants, justes = [], [], [], 0
    for _ in range(5):
        jeton = api.post("/api/session", json={}).json()["jeton"]
        h = {"Authorization": f"Bearer {jeton}"}

        def tour(corps: dict, liste: list[float]) -> dict:
            t0 = time.perf_counter()
            c = api.post("/api/message", json=corps, headers=h).json()["consigne"]
            liste.append(time.perf_counter() - t0)
            return c

        c = tour({"texte": PREMIER}, premiers)
        while c["type"] == "consigne" and not c["question"] and not c["fin"]:
            c = tour({"etiquette": "SUIVANT"}, boutons)
        c = tour({"texte": "non il réagit pas"}, suivants)
        justes += c["step_id"] == cible
        print(f"   premier {premiers[-1]:5.2f} s   réponse libre {suivants[-1]:5.2f} s -> {c['type']} {c['step_id']}")
    print(f"   -> premier message : {stats(premiers)}")
    print(f"   -> réponse libre   : {stats(suivants)}   justes : {justes}/5")
    print(f"   -> bouton (sans LLM) : {stats(boutons)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
