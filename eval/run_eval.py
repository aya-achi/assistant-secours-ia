"""Compare deux façons de reconnaître le scénario du premier message, et écrit eval/report.md.

    (a) llm         : LLM zero-shot (Ollama). Il s'abstient quand il répond INCONNU.
    (b) similarite  : phrase d'exemple la plus proche (bge-m3 + Qdrant). Abstention sous un seuil.

Le seuil de (b) est réglé sur les messages « reglage » ; les scores ne portent que sur les messages « test ».
La darija n'entre dans le calcul qu'une fois chaque ligne relue (colonne relu = oui).

    docker compose --profile eval run --rm eval
"""

from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics
import sys
import time
from datetime import date
from pathlib import Path

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / "api"))

INCONNU = "INCONNU"


# ------------------------------------------------------------------ données et calculs (testés sans Ollama)
def lire(chemin: Path) -> list[dict]:
    with chemin.open(encoding="utf-8-sig", newline="") as f:
        lignes = list(csv.DictReader(f))
    for ligne in lignes:
        ligne["message"] = (ligne.get("correction") or "").strip() or ligne["message"]
    return lignes


def darija_relue(lignes: list[dict]) -> bool:
    return all((ligne.get("relu") or "").strip().lower() == "oui" for ligne in lignes)


def choisir_seuil(points: list[tuple[str, str, float]]) -> float:
    """points = (attendu, scénario le plus proche, similarité). Seuil qui donne le plus de bonnes décisions ;
    à égalité, le plus haut (dans le doute, on préfère le 141 à une mauvaise fiche)."""
    scores = sorted({s for *_, s in points})
    candidats = [0.0] + [(a + b) / 2 for a, b in zip(scores, scores[1:])]
    justes = lambda seuil: sum((p if s >= seuil else INCONNU) == a for a, p, s in points)  # noqa: E731
    return round(max(candidats, key=lambda c: (justes(c), c)), 3)


def p95(valeurs: list[float]) -> float:
    return sorted(valeurs)[math.ceil(0.95 * len(valeurs)) - 1]


def mesurer(resultats: list[dict]) -> dict:
    """resultats = {attendu, predit, latence}. « mauvaise_fiche » : une fiche affichée alors qu'elle n'est pas la bonne."""
    n = len(resultats)
    urgences = [r for r in resultats if r["attendu"] != INCONNU]
    par_scenario: dict[str, list[bool]] = {}
    for r in resultats:
        par_scenario.setdefault(r["attendu"], []).append(r["predit"] == r["attendu"])
    return {
        "n": n,
        "justes": sum(r["predit"] == r["attendu"] for r in resultats),
        "abstentions": sum(r["predit"] == INCONNU for r in resultats),
        "abstentions_urgence": sum(r["predit"] == INCONNU for r in urgences),
        "urgences": len(urgences),
        "mauvaise_fiche": sum(r["predit"] not in (INCONNU, r["attendu"]) for r in resultats),
        "par_scenario": {k: (sum(v), len(v)) for k, v in par_scenario.items()},
        "latence_moyenne": statistics.mean(r["latence"] for r in resultats),
        "latence_p95": p95([r["latence"] for r in resultats]),
    }


def part(a: int, n: int) -> str:
    return f"{100 * a / n:.0f} % ({a}/{n})" if n else "non mesuré"


def rapport(mesures: dict[str, dict], erreurs: dict[str, list[dict]], infos: dict) -> str:
    m = list(mesures)
    ligne = lambda titre, f: f"| {titre} | " + " | ".join(f(mesures[x]) for x in m) + " |"  # noqa: E731
    o = ["# Évaluation : reconnaître le scénario du premier message", ""]
    if not infos["darija"]:
        o += ["> **Résultats provisoires.** Darija : non mesuré (messages en attente de relecture).", ""]
    o += [
        f"Mesuré le {infos['date']}, {infos['machine']}. Messages **synthétiques** : écrits pour le projet, pas de vrais appels.",
        "",
        f"- Notés : {infos['n_test']} messages « test ». Réglage du seuil : {infos['n_reglage']} autres messages, exclus des scores.",
        f"- (a) LLM zero-shot : `{infos['llm']}`, température 0. Il s'abstient en répondant INCONNU.",
        f"- (b) Similarité : `{infos['embed']}`, {infos['n_exemples']} phrases d'exemple dans Qdrant, seuil {infos['seuil']}.",
        "- S'abstenir affiche « Appelez le 141 ». C'est la bonne réponse pour un message hors sujet ou trop vague.",
        "", "## Résultats", "",
        "| | " + " | ".join(NOMS[x] for x in m) + " |", "|---|" + "---|" * len(m),
        ligne("Exactitude", lambda x: f"**{part(x['justes'], x['n'])}**"),
        ligne("Mauvaise fiche affichée", lambda x: part(x["mauvaise_fiche"], x["n"])),
        ligne("Abstention, tous messages", lambda x: part(x["abstentions"], x["n"])),
        ligne("Abstention sur une vraie urgence", lambda x: part(x["abstentions_urgence"], x["urgences"])),
        ligne("Latence moyenne", lambda x: f"{x['latence_moyenne']:.2f} s"),
        ligne("Latence p95", lambda x: f"{x['latence_p95']:.2f} s"),
        "", "## Exactitude par scénario", "",
        "| Scénario attendu | " + " | ".join(NOMS[x] for x in m) + " |", "|---|" + "---|" * len(m),
    ]
    for s in mesures[m[0]]["par_scenario"]:
        nom = "INCONNU (141 attendu)" if s == INCONNU else s
        o.append(f"| {nom} | " + " | ".join("{}/{}".format(*mesures[x]["par_scenario"][s]) for x in m) + " |")
    for groupe, sous in infos["groupes"].items():
        if len(infos["groupes"]) > 1:
            o += ["", f"{groupe} : " + " ; ".join(f"{NOMS[x]} {part(*sous[x])}" for x in m) + "."]
    o += ["", "## Erreurs", ""]
    for x in m:
        o += [f"**{NOMS[x]}**", ""]
        o += [f"- « {e['message']} » : attendu `{e['attendu']}`, obtenu `{e['predit']}`" for e in erreurs[x]] or ["- aucune"]
        o.append("")
    o += [
        "## Limites", "",
        f"- Petit jeu ({infos['n_test']} messages) : un message vaut {100 / infos['n_test']:.1f} points, les écarts faibles ne veulent rien dire.",
        "- Messages et phrases d'exemple ont le même auteur, ce qui avantage la similarité : de vrais messages donneraient sans doute un score plus bas.",
        "- Latences mesurées sur un PC portable sans carte graphique, modèles déjà en mémoire, un message à la fois.", "",
    ]
    return "\n".join(o)


NOMS = {"llm": "(a) LLM zero-shot", "similarite": "(b) Similarité"}


# ------------------------------------------------------------------ mesure (Ollama + Qdrant)
def main() -> int:
    from app.config import Settings
    from app.llm import PROMPT_SCENARIO, SCHEMA_SCENARIO, ClassifieurOllama
    from app.similarite import IndexExemples, charger_exemples
    from app.store import EmbeddeurOllama, creer_client

    s = Settings(jwt_secret="x" * 32)
    messages, darija = lire(ICI / "messages.csv"), lire(ICI / "messages_darija.csv")
    avec_darija = darija_relue(darija)
    if avec_darija:
        messages += darija
    reglage = [m for m in messages if m["usage"] == "reglage"]
    test = [m for m in messages if m["usage"] == "test"]
    print(f"{len(test)} messages notés, {len(reglage)} de réglage, darija : {'oui' if avec_darija else 'non relue, exclue'}", flush=True)

    # (b) similarité, dans une collection à part pour ne pas toucher à celle de l'application
    client = creer_client(s.qdrant_url)
    exemples = charger_exemples(s.fiches_dir)
    index = IndexExemples(client, EmbeddeurOllama(s.ollama_url, s.embed_model, timeout=300), "exemples_eval")
    index.ingerer(exemples)
    predictions: dict[str, list[dict]] = {"llm": [], "similarite": []}
    try:
        index.plus_proche("préchauffage")
        seuil = choisir_seuil([(m["scenario"], p.value, sc) for m in reglage for p, sc in [index.plus_proche(m["message"])]])
        for m in test:
            t0 = time.perf_counter()
            proche, score = index.plus_proche(m["message"])
            latence = time.perf_counter() - t0
            predictions["similarite"].append({**m, "attendu": m["scenario"], "predit": proche.value if score >= seuil else INCONNU, "proche": proche.value, "score": round(score, 3), "latence": latence})
    finally:
        client.delete_collection(index.collection)
    print(f"similarité terminée, seuil {seuil}", flush=True)

    # (a) LLM. Réponses gardées dans resultats_llm.json : une relance ne refait que les messages nouveaux.
    fichier = ICI / "resultats_llm.json"
    cache = json.loads(fichier.read_text(encoding="utf-8")) if fichier.exists() else {}
    version = hashlib.sha256((s.llm_model + PROMPT_SCENARIO + json.dumps(SCHEMA_SCENARIO)).encode()).hexdigest()[:8]
    llm = ClassifieurOllama(s.ollama_url, s.llm_model, timeout=120)
    chaud = False
    for i, m in enumerate(test, 1):
        cle = f"{version}|{m['message']}"
        if cle not in cache:
            if not chaud:
                llm.classer_scenario("préchauffage")
                chaud = True
            t0 = time.perf_counter()
            # Appel direct : une panne doit arrêter la mesure, pas passer pour une abstention.
            brut = llm._chat(PROMPT_SCENARIO, m["message"], SCHEMA_SCENARIO)
            latence = time.perf_counter() - t0
            try:
                predit = json.loads(brut)["scenario"]
            except (ValueError, KeyError):
                predit = INCONNU  # même règle que l'application
            cache[cle] = {"predit": predit, "latence": round(latence, 3)}
            fichier.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"llm {i}/{len(test)} {latence:.1f} s", flush=True)
        predictions["llm"].append({**m, "attendu": m["scenario"], **cache[cle]})

    mesures = {x: mesurer(r) for x, r in predictions.items()}
    langues = {"Français": "fr", "Darija": "darija"} if avec_darija else {"Français": "fr"}
    infos = {
        "darija": avec_darija, "date": date.today().isoformat(), "machine": "PC portable i5-10310U, sans carte graphique",
        "n_test": len(test), "n_reglage": len(reglage), "n_exemples": len(exemples),
        "llm": s.llm_model, "embed": s.embed_model, "seuil": seuil,
        "groupes": {nom: {x: (sum(r["predit"] == r["attendu"] for r in rs if r["langue"] == l), sum(r["langue"] == l for r in rs)) for x, rs in predictions.items()} for nom, l in langues.items()},
    }
    erreurs = {x: [r for r in rs if r["predit"] != r["attendu"]] for x, rs in predictions.items()}
    choix = ICI / "choix.md"  # conclusion écrite à la main après lecture des chiffres
    texte = rapport(mesures, erreurs, infos) + (choix.read_text(encoding="utf-8") if choix.exists() else "")
    (ICI / "report.md").write_text(texte, encoding="utf-8", newline="\n")
    print(texte)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
