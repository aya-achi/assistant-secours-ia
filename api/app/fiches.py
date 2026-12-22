"""Chargement des fiches YAML : la référence de tout texte que l'API a le droit d'envoyer."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import yaml

from .schemas import ETAPE_REPLI, Fiche, Langue, MessagesSysteme, Scenario


class Catalogue:
    """Fiches validées par Pydantic + messages système. Chargé une fois au démarrage."""

    def __init__(self, fiches: dict[Scenario, Fiche], messages: MessagesSysteme) -> None:
        self.fiches = fiches
        self.messages = messages
        for fiche in fiches.values():
            for etape in fiche.steps:
                for cible in [*(etape.reponses or {}).values(), etape.next]:
                    if cible and "/" in cible and self.resoudre(fiche.id.value, cible) is None:
                        raise ValueError(f"{fiche.id.value}/{etape.id} : la cible « {cible} » n'existe pas")

    @classmethod
    def charger(cls, dossier: Path) -> Catalogue:
        dossier = Path(dossier)
        fiches: dict[Scenario, Fiche] = {}
        for chemin in sorted((dossier / "fiches").glob("*.yaml")):
            with chemin.open(encoding="utf-8") as f:
                try:
                    fiche = Fiche.model_validate(yaml.safe_load(f))
                except ValueError as erreur:
                    raise ValueError(f"fiche invalide {chemin.name} : {erreur}") from erreur
            if fiche.id in fiches:
                raise ValueError(f"deux fiches pour le scénario {fiche.id.value}")
            fiches[fiche.id] = fiche
        if not fiches:
            raise ValueError(f"aucune fiche dans {dossier / 'fiches'}")
        with (dossier / "messages_systeme.yaml").open(encoding="utf-8") as f:
            messages = MessagesSysteme.model_validate(yaml.safe_load(f))
        return cls(fiches, messages)

    def fiche(self, scenario: str | Scenario | None) -> Fiche | None:
        try:
            return self.fiches.get(Scenario(scenario)) if scenario else None
        except ValueError:
            return None

    def resoudre(self, scenario: str, cible: str) -> tuple[str, str] | None:
        """« etape » reste dans la fiche courante, « fiche/etape » passe à une autre fiche."""
        nom, _, step_id = cible.rpartition("/")
        nom = nom or scenario
        fiche = self.fiche(nom)
        return (nom, step_id) if fiche and fiche.etape(step_id) else None

    def texte_etape(self, scenario: str | Scenario, step_id: str, lang: str | Langue) -> str | None:
        """Texte exact d'une étape dans une langue, sans repli vers une autre langue."""
        fiche = self.fiche(scenario)
        etape = fiche.etape(step_id) if fiche else None
        if etape is None:
            return None
        return etape.texte.get(Langue(lang)) or None

    def texte_message(self, cle: str, lang: str | Langue) -> tuple[str, Langue]:
        """Message système dans la langue demandée, ou en français s'il n'est pas traduit."""
        textes = self.messages.messages[cle]
        lang = Langue(lang)
        if textes.get(lang, "").strip():
            return textes[lang], lang
        return textes[Langue.FR], Langue.FR

    def points(self) -> Iterator[dict]:
        """Un enregistrement par étape et par langue remplie : ce qui part dans Qdrant."""
        for fiche in self.fiches.values():
            for etape in fiche.steps:
                for lang, texte in etape.texte.items():
                    if not texte.strip():
                        continue
                    yield {
                        "scenario": fiche.id.value,
                        "step_id": etape.id,
                        "lang": lang.value,
                        "texte": texte,
                        "source": fiche.source_de(etape).model_dump(),
                        "page": fiche.source_de(etape).page,
                        "version": fiche.version,
                        "status": fiche.status,
                        "texte_source": etape.texte_source,
                    }

    def textes_autorises(self) -> set[str]:
        """Tous les textes que l'API peut envoyer (utilisé par les tests de sûreté)."""
        textes = {p["texte"] for p in self.points()}
        textes |= {t for m in self.messages.messages.values() for t in m.values() if t.strip()}
        return textes


__all__ = ["Catalogue", "ETAPE_REPLI"]
