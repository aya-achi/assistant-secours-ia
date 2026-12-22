r"""Graphe LangGraph à nœuds fixes.

    START -> aiguiller -> classer_scenario -> emettre -> END
                      \-> avancer ---------/
                      \-> emettre (fin ou repli : on renvoie la même chose)

- classer_scenario (1er message) : LLM zero-shot + NER, puis étape 1 de la fiche,
  ou repli 141 si INCONNU ou si la fiche n'existe pas encore.
- avancer (messages suivants) : l'étiquette vient du bouton, sinon du LLM ; la transition
  est lue dans la fiche YAML. INCONNU ou réponse non prévue : repli 141.
- emettre : texte lu dans Qdrant par filtre exact, puis contrôle « texte = fiche ».
  Le LLM n'intervient jamais ici.

État par session, conservé par le checkpointer (thread_id = identifiant de session).
"""

from __future__ import annotations

import logging
import operator
from datetime import datetime, timezone
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

try:
    from langgraph.checkpoint.memory import MemorySaver
except ImportError:  # nom récent
    from langgraph.checkpoint.memory import InMemorySaver as MemorySaver

from .fiches import Catalogue
from .guardrails import verifier_sortie
from .llm import Classifieur
from .schemas import ETAPE_REPLI, Consigne, Etiquette, Langue, Scenario
from .store import StoreFiches

log = logging.getLogger(__name__)


class EtatSession(TypedDict, total=False):
    # entrées du tour
    entree: str  # message du témoin, déjà masqué par Presidio
    etiquette: str | None  # bouton pressé : court-circuite le LLM
    lang: str
    # état persistant
    scenario: str | None  # fiche en cours : change quand une étape mène à une autre fiche
    scenario_initial: str | None  # classement du premier message, gardé pour le bilan
    etape: str | None
    entites: dict
    bilan: dict
    termine: bool
    historique: Annotated[list, operator.add]
    # sortie du tour
    sortie: dict


def consigne_repli(catalogue: Catalogue, scenario: str | None, lang: str) -> Consigne:
    texte, lang_effective = catalogue.texte_message(ETAPE_REPLI, lang)
    sc = Scenario(scenario) if scenario else None
    consigne = Consigne(
        type="repli",
        scenario=sc,
        step_id=ETAPE_REPLI,
        lang=lang_effective,
        texte=texte,
        source=None,
        page=None,
        version=catalogue.messages.version,
        status=catalogue.messages.status,
        question=False,
        reponses=[],
        fin=True,
    )
    return verifier_sortie(consigne, catalogue)


class EtapeIntrouvable(Exception):
    pass


def consigne_etape(catalogue: Catalogue, store: StoreFiches, scenario: str, step_id: str, lang: str) -> Consigne:
    """Texte lu dans Qdrant (langue demandée, sinon français), puis vérifié contre la fiche."""
    fiche = catalogue.fiche(scenario)
    etape = fiche.etape(step_id) if fiche else None
    if etape is None:
        raise EtapeIntrouvable(f"{scenario}/{step_id}")
    for lang_essai in dict.fromkeys([lang, Langue.FR.value]):
        point = store.etape(scenario, step_id, lang_essai)
        if point:
            break
    else:
        raise EtapeIntrouvable(f"{scenario}/{step_id}/{lang}")
    if etape.question:
        boutons = list(etape.reponses)
    else:
        boutons = [] if etape.fin else [Etiquette.SUIVANT]
    consigne = Consigne(
        type="consigne",
        scenario=fiche.id,
        step_id=etape.id,
        lang=Langue(point["lang"]),
        texte=point["texte"],
        source=fiche.source_de(etape),
        page=fiche.source_de(etape).page,
        version=point["version"],
        status=point["status"],
        question=etape.question,
        reponses=boutons,
        libelles=etape.libelles or {},
        fin=etape.fin,
    )
    return verifier_sortie(consigne, catalogue)


def construire_graphe(catalogue: Catalogue, store: StoreFiches, llm: Classifieur, checkpointer=None):
    def aiguiller(etat: EtatSession) -> str:
        if etat.get("termine") or etat.get("etape") == ETAPE_REPLI:
            return "emettre"
        if not etat.get("etape"):
            return "classer_scenario"
        return "avancer"

    def classer_scenario(etat: EtatSession) -> dict:
        if etat.get("etiquette") or not etat.get("entree"):
            # Un bouton avant toute description : rien à classer.
            scenario, entites = Scenario.INCONNU, {}
        else:
            resultat = llm.classer_scenario(etat["entree"])
            scenario, entites = resultat.scenario, resultat.entites.model_dump()
        fiche = catalogue.fiche(scenario)
        log.info("scénario : %s (fiche %s)", scenario.value, "trouvée" if fiche else "absente")
        return {
            "scenario": None if scenario is Scenario.INCONNU else scenario.value,
            "scenario_initial": None if scenario is Scenario.INCONNU else scenario.value,
            "entites": entites,
            "bilan": {},
            "etape": fiche.premiere_etape if fiche else ETAPE_REPLI,
        }

    def aller_a(scenario: str, cible: str) -> dict:
        if cible == ETAPE_REPLI:
            return {"etape": ETAPE_REPLI}
        nouveau, step_id = catalogue.resoudre(scenario, cible)  # cibles vérifiées au chargement
        return {"scenario": nouveau, "etape": step_id}

    def avancer(etat: EtatSession) -> dict:
        fiche = catalogue.fiche(etat["scenario"])
        etape = fiche.etape(etat["etape"]) if fiche else None
        if etape is None:
            return {"etape": ETAPE_REPLI}
        if not etape.question:
            # Étape sans question : « Suivant » ou n'importe quel message passe à la suivante.
            return aller_a(etat["scenario"], etape.next)
        if etat.get("etiquette"):
            etiquette = Etiquette(etat["etiquette"])
        else:
            # La question de la fiche sert de contexte au classifieur ; elle n'est jamais réécrite.
            question = etape.texte.get(Langue.FR, "")
            if etape.libelles:
                question += " Réponses possibles : " + " ; ".join(f"{e.value} = {l}" for e, l in etape.libelles.items())
            etiquette = llm.classer_reponse(etat.get("entree", ""), list(etape.reponses), question=question)
        if etiquette not in etape.reponses:
            log.info("réponse %s non prévue à l'étape %s : repli", etiquette.value, etape.id)
            return {"etape": ETAPE_REPLI}
        bilan = dict(etat.get("bilan") or {})
        if etape.bilan:
            bilan[etape.bilan] = etiquette.value
        return {**aller_a(etat["scenario"], etape.reponses[etiquette]), "bilan": bilan}

    def emettre(etat: EtatSession) -> dict:
        lang = etat.get("lang") or Langue.FR.value
        etape = etat.get("etape") or ETAPE_REPLI
        try:
            if etape == ETAPE_REPLI:
                consigne = consigne_repli(catalogue, etat.get("scenario"), lang)
            else:
                consigne = consigne_etape(catalogue, store, etat["scenario"], etape, lang)
        except Exception as erreur:  # étape absente, Qdrant indisponible, texte hors fiche...
            log.error("émission impossible (%s) : repli", type(erreur).__name__)
            etape = ETAPE_REPLI
            consigne = consigne_repli(catalogue, etat.get("scenario"), lang)
        maintenant = datetime.now(timezone.utc).isoformat(timespec="seconds")
        trace = [{"t": maintenant, "de": "agent", "type": consigne.type, "step_id": consigne.step_id}]
        if etat.get("entree") or etat.get("etiquette"):
            trace.insert(0, {"t": maintenant, "de": "temoin", "texte": etat.get("entree"), "etiquette": etat.get("etiquette")})
        return {
            "etape": etape,
            "termine": consigne.fin,
            "sortie": consigne.model_dump(mode="json"),
            "historique": trace,
        }

    graphe = StateGraph(EtatSession)
    graphe.add_node("classer_scenario", classer_scenario)
    graphe.add_node("avancer", avancer)
    graphe.add_node("emettre", emettre)
    graphe.add_conditional_edges(START, aiguiller, ["classer_scenario", "avancer", "emettre"])
    graphe.add_edge("classer_scenario", "emettre")
    graphe.add_edge("avancer", "emettre")
    graphe.add_edge("emettre", END)
    return graphe.compile(checkpointer=checkpointer or MemorySaver())
