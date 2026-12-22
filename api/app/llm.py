"""Le LLM ne fait que CLASSER. Il ne produit jamais de texte affiché au témoin.

Deux tâches, chacune avec une sortie JSON contrainte par un schéma Pydantic :
1. classer_scenario : scénario (zero-shot parmi 6 + INCONNU) et entités (NER) ;
2. classer_reponse  : réponse du témoin parmi les étiquettes attendues par l'étape.
Toute erreur (réseau, JSON invalide, valeur hors énumération) donne INCONNU, donc le repli 141.

LLM_MODE=simule remplace Ollama par des règles de mots-clés déterministes (démo, tests).
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterable
from typing import Protocol

import httpx
from pydantic import ValidationError

from .schemas import ETIQUETTES_LLM, Entites, Etiquette, ResultatReponse, ResultatScenario, Scenario

log = logging.getLogger(__name__)

INCONNU = ResultatScenario(scenario=Scenario.INCONNU)


class Classifieur(Protocol):
    def classer_scenario(self, texte: str) -> ResultatScenario: ...

    def classer_reponse(self, texte: str, attendues: Iterable[Etiquette], question: str = "") -> Etiquette: ...


def _filtrer(etiquette: Etiquette, attendues: Iterable[Etiquette]) -> Etiquette:
    """Une étiquette valide mais non prévue par l'étape est traitée comme INCONNU."""
    return etiquette if etiquette in set(attendues) else Etiquette.INCONNU


def _mots_du_temoin(entites: Entites, texte: str) -> Entites:
    """Les entités s'affichent dans le bilan : on ne garde que celles copiées telles quelles du message.
    Un texte écrit par le modèle n'atteint donc jamais l'écran."""
    message = normaliser(texte)
    present = lambda e: bool(e and e.strip()) and normaliser(e) in message  # noqa: E731
    return Entites(
        mecanisme=entites.mecanisme if present(entites.mecanisme) else None,
        localisation=entites.localisation if present(entites.localisation) else None,
        symptomes=[s for s in entites.symptomes if present(s)],
    )


# --------------------------------------------------------------------------- Ollama

PROMPT_SCENARIO = """Tu es un classifieur de messages d'urgence. Tu ne donnes JAMAIS de conseil,
de consigne ni d'explication : tu renvoies uniquement le JSON demandé.

Choisis le scénario parmi :
- arret_cardiaque : une personne s'effondre, ne répond pas ou ne respire pas
- etouffement : une personne s'étouffe, a avalé de travers, ne peut plus parler ni tousser
- hemorragie_externe : une personne saigne abondamment
- brulure : une personne est brûlée (feu, liquide chaud, produit, électricité)
- inconscience : une personne a perdu connaissance ou s'est évanouie
- avc : visage qui tombe, bras faible, difficulté soudaine à parler
- INCONNU : le message ne permet pas de choisir avec certitude

Entités, avec les mots du témoin, null si absentes (n'invente rien) :
- mecanisme : ce qui s'est passé (chute, accident...)
- localisation : partie du corps ou lieu mentionné
- symptomes : liste des signes mentionnés

Le message peut être en français, en arabe, en darija ou en amazigh."""

PROMPT_REPONSE = """Tu es un classifieur. Tu ne donnes JAMAIS de conseil ni de consigne.
Le témoin d'une urgence répond à la question : « {question} ».
Classe sa réponse avec UNE étiquette parmi : {etiquettes}.
Si la réponse est ambiguë, hors sujet ou incompréhensible, renvoie INCONNU.
Le message peut être en français, en arabe, en darija ou en amazigh."""

SCHEMA_SCENARIO = {
    "type": "object",
    "properties": {
        "scenario": {"type": "string", "enum": [s.value for s in Scenario]},
        "entites": {
            "type": "object",
            "properties": {
                "mecanisme": {"type": ["string", "null"]},
                "localisation": {"type": ["string", "null"]},
                "symptomes": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    "required": ["scenario", "entites"],
}


class ClassifieurOllama:
    def __init__(self, url: str, modele: str, timeout: float = 30.0, client: httpx.Client | None = None) -> None:
        self.modele = modele
        self.client = client or httpx.Client(base_url=url.rstrip("/"), timeout=timeout)

    def _chat(self, systeme: str, message: str, schema: dict) -> str:
        r = self.client.post(
            "/api/chat",
            json={
                "model": self.modele,
                "stream": False,
                "format": schema,  # sortie structurée : Ollama contraint le JSON au schéma
                "options": {"temperature": 0, "num_predict": 200},
                "messages": [{"role": "system", "content": systeme}, {"role": "user", "content": message}],
            },
        )
        r.raise_for_status()
        return r.json()["message"]["content"]

    def classer_scenario(self, texte: str) -> ResultatScenario:
        try:
            resultat = ResultatScenario.model_validate_json(self._chat(PROMPT_SCENARIO, texte, SCHEMA_SCENARIO))
            return resultat.model_copy(update={"entites": _mots_du_temoin(resultat.entites, texte)})
        except (httpx.HTTPError, ValidationError, KeyError, TypeError, ValueError) as erreur:
            log.warning("classer_scenario -> INCONNU (%s)", type(erreur).__name__)
            return INCONNU

    def classer_reponse(self, texte: str, attendues: Iterable[Etiquette], question: str = "") -> Etiquette:
        attendues = [e for e in attendues if e in ETIQUETTES_LLM]
        choix = [*(e.value for e in attendues), Etiquette.INCONNU.value]
        schema = {
            "type": "object",
            "properties": {"etiquette": {"type": "string", "enum": choix}},
            "required": ["etiquette"],
        }
        systeme = PROMPT_REPONSE.format(question=question or "question de la fiche", etiquettes=", ".join(choix))
        try:
            resultat = ResultatReponse.model_validate_json(self._chat(systeme, texte, schema))
        except (httpx.HTTPError, ValidationError, KeyError, TypeError, ValueError) as erreur:
            log.warning("classer_reponse -> INCONNU (%s)", type(erreur).__name__)
            return Etiquette.INCONNU
        return _filtrer(resultat.etiquette, attendues)


# --------------------------------------------------------------------------- simulé


def normaliser(texte: str) -> str:
    """Minuscules, sans accents, apostrophes et ponctuation remplacées par des espaces."""
    texte = unicodedata.normalize("NFKD", texte.lower())
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    return " " + re.sub(r"[^\w]+", " ", texte).strip() + " "


# Ordre important : le premier scénario reconnu l'emporte.
MOTS_SCENARIO: list[tuple[Scenario, tuple[str, ...]]] = [
    (Scenario.ETOUFFEMENT, (" etouff", " avale de travers", " coince dans la gorge", " etrangl")),
    (Scenario.AVC, (" avc ", " visage paralyse", " visage tombe", " visage est tout de travers", " bouche de travers", " bouche tombe", " parle mal", " parle bizarre", " n arrive plus a parler", " bras engourdi")),
    (Scenario.BRULURE, (" brul", " eau bouillante", " huile chaude")),
    (Scenario.HEMORRAGIE_EXTERNE, (" saign", " hemorragie", " sang ", " pisse le sang")),
    (Scenario.INCONSCIENCE, (" dans les pommes",)),  # avant « tombe », trop général
    (
        Scenario.ARRET_CARDIAQUE,
        (" respire pas", " respire plus", " repond pas", " repond plus", " tombe", " effondre", " arret cardiaque", " coeur "),
    ),
    (Scenario.INCONSCIENCE, (" evanoui", " inconscient", " perdu connaissance", " malaise")),
]
# Forme affichée dans le bilan (les mots-clés sont cherchés sans accents).
AFFICHAGE = {
    "etouff": "s'étouffe", "avale de travers": "avalé de travers", "coince dans la gorge": "coincé dans la gorge",
    "visage paralyse": "visage paralysé", "brul": "brûlure", "saign": "saigne", "hemorragie": "hémorragie",
    "respire pas": "ne respire pas", "respire plus": "ne respire plus", "repond pas": "ne répond pas",
    "repond plus": "ne répond plus", "tombe": "tombé", "effondre": "effondré", "coeur": "cœur",
    "evanoui": "évanoui", "perdu connaissance": "a perdu connaissance",
    "etrangl": "s'étrangle", "visage tombe": "visage qui tombe", "visage est tout de travers": "visage de travers", "bras engourdi": "bras engourdi",
}
MOTS_MECANISME = {" tomb": "chute", " chute": "chute", " accident": "accident", " noy": "noyade", " electr": "électrisation"}
MOTS_LOCALISATION = (
    "tete", "visage", "cou", "poitrine", "ventre", "dos", "bras", "main", "jambe", "pied", "maison", "rue", "plage", "travail",
)


class ClassifieurSimule:
    """Règles de mots-clés déterministes : la démo et les tests tournent sans Ollama."""

    def classer_scenario(self, texte: str) -> ResultatScenario:
        t = normaliser(texte)
        scenario, symptomes = Scenario.INCONNU, []
        for candidat, mots in MOTS_SCENARIO:
            trouves = [AFFICHAGE.get(m.strip(), m.strip()) for m in mots if m in t]
            if trouves:
                scenario, symptomes = candidat, trouves
                break
        mecanisme = next((v for k, v in MOTS_MECANISME.items() if k in t), None)
        localisation = next((m for m in MOTS_LOCALISATION if f" {m} " in t), None)
        return ResultatScenario(
            scenario=scenario, entites=Entites(mecanisme=mecanisme, localisation=localisation, symptomes=symptomes)
        )

    def classer_reponse(self, texte: str, attendues: Iterable[Etiquette], question: str = "") -> Etiquette:
        t = normaliser(texte)
        if any(m in t for m in (" respire pas", " respire plus", " ne respire", " respire toujours pas")):
            etiquette = Etiquette.NE_RESPIRE_PAS
        elif " respire" in t:
            etiquette = Etiquette.RESPIRE
        elif any(m in t for m in (" saigne plus", " saigne pas", " arrete de saigner")):
            etiquette = Etiquette.NON
        elif " saign" in t or " sang " in t:
            etiquette = Etiquette.SAIGNE
        elif any(m in t for m in (" oui ", " ouais ", " yes ", " iyeh ", " wah ", " ih ")):
            etiquette = Etiquette.OUI
        elif any(m in t for m in (" non ", " nan ", " no ", " repond pas", " repond plus", " bouge pas", " bouge plus", " reagit pas", " reagit plus")):
            # « pas » seul est trop ambigu (« je sais pas ») : en cas de doute, INCONNU, donc repli 141.
            etiquette = Etiquette.NON
        else:
            etiquette = Etiquette.INCONNU
        return _filtrer(etiquette, attendues)


def creer_classifieur(mode: str, url: str, modele: str, timeout: float) -> Classifieur:
    if mode == "simule":
        return ClassifieurSimule()
    return ClassifieurOllama(url, modele, timeout=timeout)


__all__ = ["Classifieur", "ClassifieurOllama", "ClassifieurSimule", "creer_classifieur"]
