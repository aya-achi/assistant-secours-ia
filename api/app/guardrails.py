"""Garde-fous d'entrée et de sortie.

Entrée : les données personnelles (noms, téléphones, e-mails) sont masquées AVANT d'atteindre
le LLM, l'historique ou les journaux. Presidio si le modèle spaCy français est installé,
sinon un repli par expressions régulières (les regex s'appliquent dans tous les cas).

Sortie : toute consigne est revalidée par Pydantic, puis son texte est comparé caractère par
caractère au texte de la fiche YAML. Au moindre écart, la consigne n'est pas envoyée.
"""

from __future__ import annotations

import logging
import re

from .fiches import Catalogue
from .schemas import ETAPE_REPLI, Consigne

log = logging.getLogger(__name__)


# --------------------------------------------------------------------------- entrée

_REGEX = [
    ("<EMAIL>", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    # Maroc : 06 12 34 56 78, 0612345678, +212 6 12 34 56 78, 00212612345678 ; et formats proches.
    ("<TELEPHONE>", re.compile(r"(?:(?:\+|00)\d{3}[\s.-]?\d|\b0\d)(?:[\s.-]?\d{2}){4}\b")),
    # « je m'appelle Karim », « il s'appelle Fatima Zahra », « c'est Mme Benali »
    (
        "<PERSONNE>",
        re.compile(
            r"(?i)(?<=\bappelle\s)[A-ZÀ-Ý][\wÀ-ÿ'-]+(?:\s+[A-ZÀ-Ý][\wÀ-ÿ'-]+)?"
            r"|(?<=\bM\.\s)[A-ZÀ-Ý][\wÀ-ÿ'-]+|(?<=\bMme\s)[A-ZÀ-Ý][\wÀ-ÿ'-]+|(?<=\bMlle\s)[A-ZÀ-Ý][\wÀ-ÿ'-]+"
        ),
    ),
]


def _masquer_regex(texte: str) -> str:
    for jeton, motif in _REGEX:
        texte = motif.sub(jeton, texte)
    return texte


class MasqueurPII:
    """Masque les données personnelles. `moteur` vaut « presidio » ou « regex »."""

    def __init__(self, utiliser_presidio: bool = True, modele_spacy: str = "fr_core_news_sm") -> None:
        self.moteur = "regex"
        self._analyseur = self._anonymiseur = None
        if utiliser_presidio:
            try:
                self._initialiser_presidio(modele_spacy)
                self.moteur = "presidio"
            except Exception as erreur:  # paquet ou modèle spaCy absent
                log.warning("Presidio indisponible (%s) : repli regex", type(erreur).__name__)

    def _initialiser_presidio(self, modele_spacy: str) -> None:
        import spacy.util

        # Sans ce contrôle, Presidio tenterait de télécharger le modèle : jamais d'appel réseau au runtime.
        if not spacy.util.is_package(modele_spacy):
            raise ModuleNotFoundError(f"modèle spaCy {modele_spacy} absent")
        from presidio_analyzer import AnalyzerEngine, RecognizerRegistry
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_analyzer.predefined_recognizers import EmailRecognizer, PhoneRecognizer, SpacyRecognizer
        from presidio_anonymizer import AnonymizerEngine
        from presidio_anonymizer.entities import OperatorConfig

        moteur_nlp = NlpEngineProvider(
            nlp_configuration={
                "nlp_engine_name": "spacy",
                "models": [{"lang_code": "fr", "model_name": modele_spacy}],
                "ner_model_configuration": {
                    "model_to_presidio_entity_mapping": {"PER": "PERSON", "PERSON": "PERSON"},
                    "low_confidence_score_multiplier": 0.4,
                    "low_score_entity_names": [],
                },
            }
        ).create_engine()
        registre = RecognizerRegistry(supported_languages=["fr"])
        registre.add_recognizer(SpacyRecognizer(supported_language="fr", supported_entities=["PERSON"]))
        registre.add_recognizer(EmailRecognizer(supported_language="fr"))
        registre.add_recognizer(PhoneRecognizer(supported_language="fr", supported_regions=("MA", "FR")))
        self._analyseur = AnalyzerEngine(nlp_engine=moteur_nlp, registry=registre, supported_languages=["fr"])
        self._anonymiseur = AnonymizerEngine()
        self._operateurs = {
            "PERSON": OperatorConfig("replace", {"new_value": "<PERSONNE>"}),
            "PHONE_NUMBER": OperatorConfig("replace", {"new_value": "<TELEPHONE>"}),
            "EMAIL_ADDRESS": OperatorConfig("replace", {"new_value": "<EMAIL>"}),
        }

    def masquer(self, texte: str) -> str:
        texte = _masquer_regex(texte)
        if self._analyseur is None:
            return texte
        try:
            resultats = self._analyseur.analyze(texte, language="fr", score_threshold=0.5)
            return self._anonymiseur.anonymize(texte, resultats, operators=self._operateurs).text
        except Exception as erreur:  # un échec de Presidio ne doit jamais bloquer l'urgence
            log.warning("Presidio a échoué (%s) : texte masqué par regex seulement", type(erreur).__name__)
            return texte


def nettoyer_entree(texte: str, longueur_max: int = 500) -> str:
    """Retire les caractères de contrôle et tronque."""
    texte = "".join(c for c in texte if c.isprintable() or c in "\n\t")
    return texte.strip()[:longueur_max]


# --------------------------------------------------------------------------- sortie


class TexteHorsFiche(Exception):
    """Une consigne ne correspond pas exactement à la fiche : elle ne doit pas partir."""


def verifier_sortie(consigne: Consigne, catalogue: Catalogue) -> Consigne:
    consigne = Consigne.model_validate(consigne.model_dump())  # Pydantic : structure et types
    if consigne.type == "repli":
        attendu, lang = catalogue.texte_message(ETAPE_REPLI, consigne.lang)
        conforme = consigne.step_id == ETAPE_REPLI and lang == consigne.lang and consigne.texte == attendu
    else:
        fiche = catalogue.fiche(consigne.scenario)
        etape = fiche.etape(consigne.step_id) if fiche else None
        attendu = catalogue.texte_etape(consigne.scenario, consigne.step_id, consigne.lang) if fiche else None
        conforme = (
            etape is not None
            and attendu is not None
            and consigne.texte == attendu
            and consigne.version == fiche.version
            and consigne.status == fiche.status
            and consigne.libelles == (etape.libelles or {})  # le texte des boutons vient aussi de la fiche
            and consigne.source == fiche.source_de(etape)
            and consigne.page == fiche.source_de(etape).page
        )
    if not conforme:
        log.error("TEXTE HORS FICHE bloqué : %s/%s/%s", consigne.scenario, consigne.step_id, consigne.lang.value)
        raise TexteHorsFiche(f"{consigne.scenario}/{consigne.step_id}/{consigne.lang.value}")
    return consigne
