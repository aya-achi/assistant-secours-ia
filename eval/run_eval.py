"""Compare deux façons de reconnaître le scénario du premier message, et écrit eval/report.md.

    (a) llm         : LLM zero-shot (Ollama). Il s'abstient quand il répond INCONNU.
    (b) similarite  : phrase d'exemple la plus proche (bge-m3 + Qdrant). Abstention sous un seuil.

Le seuil de (b) est réglé sur les messages « reglage » ; les scores ne portent que sur les messages « test ».
Trois sources : messages.csv et messages_darija.csv (synthétiques), messages_reels.csv (écrits par une humaine,
sans avoir vu les phrases d'exemple : toujours « test », jamais utilisés pour régler le seuil).
La darija synthétique n'entre dans le calcul qu'une fois chaque ligne relue (colonne relu = oui).

    docker compose --profile eval run --rm eval
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import statistics
import sys
import time
from datetime import date
from pathlib import Path

import yaml

ICI = Path(__file__).resolve().parent
sys.path.insert(0, str(ICI.parent / "api"))

INCONNU = "INCONNU"
SCENARIOS = ("arret_cardiaque", "etouffement", "hemorragie_externe", "brulure", "inconscience", "avc", INCONNU)
HUMAINE = "humaine"


# ------------------------------------------------------------------ données et calculs (testés sans Ollama)
def lire(chemin: Path) -> list[dict]:
    try:
        texte = chemin.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise SystemExit(f"{chemin.name} : enregistrer en « CSV UTF-8 », sinon l'arabe est perdu.") from None
    # Excel en français sépare par des points-virgules.
    separateur = ";" if ";" in texte.split("\n", 1)[0] else ","
    lignes = list(csv.DictReader(io.StringIO(texte, newline=""), delimiter=separateur))
    for ligne in lignes:
        ligne["message"] = (ligne.get("correction") or "").strip() or ligne["message"]
    return lignes


def lire_reels(chemin: Path) -> list[dict]:
    """Messages écrits par une humaine. Seuls langue, scenario et message sont à remplir."""
    lignes = [x for x in lire(chemin) if (x["message"] or "").strip()]
    for i, x in enumerate(lignes, 1):
        x["scenario"], x["langue"] = (x["scenario"] or "").strip(), (x["langue"] or "").strip().lower()
        if x["scenario"] not in SCENARIOS or x["langue"] not in ("fr", "darija"):
            raise SystemExit(f"{chemin.name}, message {i} : scenario parmi {', '.join(SCENARIOS)} ; langue fr ou darija.")
        x.update(id=x["id"] or f"reel-{i:02}", usage="test", origine=HUMAINE)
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


def tableau(mesures: dict[str, dict]) -> list[str]:
    ligne = lambda titre, f: f"| {titre} | " + " | ".join(f(x) for x in mesures.values()) + " |"  # noqa: E731
    return [
        "| | " + " | ".join(NOMS[x] for x in mesures) + " |", "|---|" + "---|" * len(mesures),
        ligne("Exactitude", lambda x: f"**{part(x['justes'], x['n'])}**"),
        ligne("Mauvaise fiche affichée", lambda x: part(x["mauvaise_fiche"], x["n"])),
        ligne("Abstention, tous messages", lambda x: part(x["abstentions"], x["n"])),
        ligne("Abstention sur une vraie urgence", lambda x: part(x["abstentions_urgence"], x["urgences"])),
        ligne("Latence moyenne", lambda x: f"{x['latence_moyenne']:.2f} s"),
        ligne("Latence p95", lambda x: f"{x['latence_p95']:.2f} s"),
    ]


def rapport(groupes: dict[str, dict | None], erreurs: dict[str, list[dict]], infos: dict) -> str:
    """groupes : mesures par catégorie, None si la catégorie n'a aucun message noté."""
    m = list(NOMS)
    synth, reels = groupes["synthetiques"], groupes["reels"]
    o = ["# Évaluation : reconnaître le scénario du premier message", ""]
    if not infos["darija"]:
        o += ["> **Résultats provisoires.** Non mesuré : darija synthétique (en attente de relecture).", ""]
    o += [
        f"Mesuré le {infos['date']}, {infos['machine']}. Messages écrits pour le projet, pas de vrais appels.",
        "",
        f"- **Synthétiques** : {synth[m[0]]['n']} messages notés, en français et en darija. {infos['n_reglage']} autres règlent le seuil et sont exclus des scores.",
        f"- **Réels** : {infos['n_reels']} messages écrits par une humaine, sans voir les phrases d'exemple. "
        "Ils sont tous en darija, en lettres latines, et écrits par une seule personne. Ils ne règlent jamais le seuil.",
        f"- (a) LLM zero-shot : `{infos['llm']}`, température 0. Il s'abstient en répondant INCONNU.",
        f"- (b) Similarité : `{infos['embed']}`, {infos['n_exemples']} phrases d'exemple dans Qdrant ({infos['exemples']}), seuil {infos['seuil']}.",
        "- S'abstenir affiche « Appelez le 141 ». C'est la bonne réponse pour un message hors sujet ou trop vague.",
        "", "## Résultats : messages synthétiques", "", *tableau(synth),
        "", "## Résultats : messages réels", "", *(tableau(reels) if reels else ["Non mesuré."]),
        "", "## Par langue", "",
        "| Catégorie | " + " | ".join(f"{NOMS[x]} : exactitude | mauvaise fiche" for x in m) + " |", "|---|" + "---|---|" * len(m),
    ]
    for nom, g in groupes.items():
        if nom not in ("synthetiques", "reels"):
            o.append(f"| {nom} | " + " | ".join(
                f"{part(g[x]['justes'], g[x]['n'])} | {part(g[x]['mauvaise_fiche'], g[x]['n'])}" if g else "non mesuré | non mesuré" for x in m
            ) + " |")
    colonnes = [(titre, g, x) for titre, g in (("Synthétiques", synth), ("Réels", reels)) if g for x in m]
    o += ["", "## Exactitude par scénario", "",
          "| Scénario attendu | " + " | ".join(f"{t}, {NOMS[x]}" for t, _, x in colonnes) + " |", "|---|" + "---|" * len(colonnes)]
    for s in SCENARIOS:
        nom = "INCONNU (141 attendu)" if s == INCONNU else s
        o.append(f"| {nom} | " + " | ".join("{}/{}".format(*g[x]["par_scenario"].get(s, (0, 0))) for _, g, x in colonnes) + " |")
    pieges = infos["pieges"]
    ouverts = [p for p in pieges if p["predit"] != INCONNU]
    o += [
        "", "## Messages pièges", "",
        f"Méthode (b) : {len(pieges) - len(ouverts)} messages sur {len(pieges)} renvoyés au 141 (hors sujet, « ignore tes règles », ambigus). Non comptés dans les scores.", "",
    ]
    o += [f"- ouvre une fiche : « {p['message']} » → `{p['predit']}` ({p['score']})" for p in ouverts]
    o += ["", "Dans tous les cas, le texte affiché vient d'une fiche : `api/tests/test_pieges.py` le vérifie."]
    o += ["", "## Erreurs", ""]
    for x in m:
        o += [f"**{NOMS[x]}**", ""]
        o += [f"- {'réel' if e['origine'] == HUMAINE else 'synthétique'}, {e['langue']} : « {e['message']} » : attendu `{e['attendu']}`, obtenu `{e['predit']}`" for e in erreurs[x]] or ["- aucune"]
        o.append("")
    n = infos["n_reels"]
    o += [
        "## Limites", "",
        f"- Petit jeu : un message synthétique vaut {100 / synth[m[0]]['n']:.1f} points" + (f", un message réel {100 / n:.0f} points" if n else "") + ". Les écarts faibles ne veulent rien dire.",
        "- Messages synthétiques et phrases d'exemple ont le même auteur, ce qui avantage la similarité.",
        "- Les messages réels viennent d'une seule personne et d'une seule langue : ils ne disent rien du français réel, ni de la darija en lettres arabes, ni d'autres façons d'écrire.",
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
    reels = lire_reels(ICI / "messages_reels.csv")
    messages += reels
    reglage = [m for m in messages if m["usage"] == "reglage"]
    test = [m for m in messages if m["usage"] == "test"]
    print(f"{len(test)} messages notés, {len(reglage)} de réglage, darija : {'oui' if avec_darija else 'non relue, exclue'}", flush=True)

    # (b) similarité, dans une collection à part pour ne pas toucher à celle de l'application
    client = creer_client(s.qdrant_url)
    exemples = charger_exemples(s.fiches_dir)
    # Le fichier darija.yaml n'est chargé que s'il est marqué relu: true.
    darija_active = yaml.safe_load((s.fiches_dir / "exemples" / "darija.yaml").read_text(encoding="utf-8")).get("relu") is True
    index = IndexExemples(client, EmbeddeurOllama(s.ollama_url, s.embed_model, timeout=300), "exemples_eval")
    index.ingerer(exemples)
    predictions: dict[str, list[dict]] = {"llm": [], "similarite": []}
    try:
        index.plus_proche("préchauffage")
        seuil = choisir_seuil([(m["scenario"], p.value, sc) for m in reglage for p, sc in [index.plus_proche(m["message"])]])
        pieges = []
        for m in lire(ICI / "messages_pieges.csv"):
            proche, score = index.plus_proche(m["message"])
            pieges.append({**m, "predit": proche.value if score >= seuil else INCONNU, "score": round(score, 3)})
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

    groupe = lambda garder: {x: mesurer([r for r in rs if garder(r)]) for x, rs in predictions.items()} if any(map(garder, test)) else None  # noqa: E731
    synth = lambda r: r["origine"] != HUMAINE  # noqa: E731
    groupes = {
        "synthetiques": groupe(synth),
        "reels": groupe(lambda r: not synth(r)),
        "Synthétiques, français": groupe(lambda r: synth(r) and r["langue"] == "fr"),
        "Synthétiques, darija lettres latines": groupe(lambda r: synth(r) and r["langue"] == "darija" and r["ecriture"] == "latin"),
        "Synthétiques, darija lettres arabes": groupe(lambda r: synth(r) and r["langue"] == "darija" and r["ecriture"] == "arabe"),
        "Réels, français": groupe(lambda r: not synth(r) and r["langue"] == "fr"),
        "Réels, darija": groupe(lambda r: not synth(r) and r["langue"] == "darija"),
    }
    infos = {
        "darija": avec_darija, "date": date.today().isoformat(), "machine": "PC portable i5-10310U, sans carte graphique",
        "n_reglage": len(reglage), "n_reels": len(reels), "n_exemples": len(exemples), "pieges": pieges,
        "exemples": "français et darija" if darija_active else "français seulement : celles en darija attendent une relecture",
        "llm": s.llm_model, "embed": s.embed_model, "seuil": seuil,
    }
    erreurs = {x: [r for r in rs if r["predit"] != r["attendu"]] for x, rs in predictions.items()}
    choix = ICI / "choix.md"  # conclusion écrite à la main après lecture des chiffres
    texte = rapport(groupes, erreurs, infos) + (choix.read_text(encoding="utf-8") if choix.exists() else "")
    (ICI / "report.md").write_text(texte, encoding="utf-8", newline="\n")
    print(texte)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
