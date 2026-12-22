"""Modèles Pydantic : énumérations, format des fiches, entrées et sorties de l'API.

Tout ce qui entre (fiches YAML, requêtes, sorties du LLM) et tout ce qui sort
(consignes, bilan) est validé par ces modèles. Une donnée invalide est refusée.
"""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_validator


class Langue(str, Enum):
    FR = "fr"
    AR = "ar"
    DARIJA = "darija"
    BER = "ber"


class Scenario(str, Enum):
    ARRET_CARDIAQUE = "arret_cardiaque"
    ETOUFFEMENT = "etouffement"
    HEMORRAGIE_EXTERNE = "hemorragie_externe"
    BRULURE = "brulure"
    INCONSCIENCE = "inconscience"
    AVC = "avc"
    INCONNU = "INCONNU"


class Etiquette(str, Enum):
    OUI = "OUI"
    NON = "NON"
    RESPIRE = "RESPIRE"
    NE_RESPIRE_PAS = "NE_RESPIRE_PAS"
    SAIGNE = "SAIGNE"
    INCONNU = "INCONNU"
    # Réservée au bouton « Suivant » des étapes sans question : jamais produite par le LLM.
    SUIVANT = "SUIVANT"


# Ce que le LLM a le droit de répondre.
ETIQUETTES_LLM: tuple[Etiquette, ...] = (
    Etiquette.OUI,
    Etiquette.NON,
    Etiquette.RESPIRE,
    Etiquette.NE_RESPIRE_PAS,
    Etiquette.SAIGNE,
    Etiquette.INCONNU,
)
# Ce qu'une fiche peut utiliser comme réponse (INCONNU mène toujours au repli).
ETIQUETTES_REPONSE = frozenset(ETIQUETTES_LLM) - {Etiquette.INCONNU}
CHAMPS_BILAN = frozenset({"conscience", "respiration", "saignement"})
ETAPE_REPLI = "repli"


# --------------------------------------------------------------------------- fiches


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    organisme: str
    document: str
    url: str
    page: str | int


class SourceEtape(BaseModel):
    """Source propre à une étape : complète ou remplace la source de la fiche."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    organisme: str | None = None
    document: str
    url: str | None = None
    page: str | int


class Etape(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    texte: dict[Langue, str]
    question: bool = False
    reponses: dict[Etiquette, str] | None = None
    next: str | None = None
    bilan: str | None = None
    fin: bool = False
    page: str | int | None = None
    source: SourceEtape | None = None
    # Phrase originale de la source (anglais), pour vérifier la traduction. Jamais affichée.
    texte_source: str | None = None
    # Texte des boutons de réponse propre à l'étape (ex. NE_RESPIRE_PAS -> « Ne respire pas normalement »).
    libelles: dict[Etiquette, str] | None = None

    @model_validator(mode="after")
    def _coherence(self) -> Etape:
        if not self.texte.get(Langue.FR, "").strip():
            raise ValueError(f"étape {self.id} : le texte fr est obligatoire")
        if self.id == ETAPE_REPLI:
            raise ValueError(f"« {ETAPE_REPLI} » est un identifiant réservé")
        if self.question:
            if not self.reponses:
                raise ValueError(f"étape {self.id} : une question doit avoir des réponses")
            interdites = set(self.reponses) - ETIQUETTES_REPONSE
            if interdites:
                raise ValueError(f"étape {self.id} : réponses interdites {sorted(e.value for e in interdites)}")
            if self.next or self.fin:
                raise ValueError(f"étape {self.id} : une question n'a ni next ni fin")
        else:
            if self.reponses or self.bilan:
                raise ValueError(f"étape {self.id} : reponses et bilan sont réservés aux questions")
            if self.fin == bool(self.next):
                raise ValueError(f"étape {self.id} : il faut soit next, soit fin: true")
        if self.libelles and (not self.question or set(self.libelles) - set(self.reponses or {})):
            raise ValueError(f"étape {self.id} : libelles uniquement pour les réponses de la question")
        if self.bilan is not None and self.bilan not in CHAMPS_BILAN:
            raise ValueError(f"étape {self.id} : champ de bilan inconnu « {self.bilan} »")
        return self


class Fiche(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Scenario
    version: str
    status: Literal["NON_VALIDE", "VALIDE"]
    source: Source
    steps: list[Etape] = Field(min_length=1)

    _index: dict[str, Etape] = PrivateAttr(default_factory=dict)

    @model_validator(mode="after")
    def _coherence(self) -> Fiche:
        if self.id is Scenario.INCONNU:
            raise ValueError("INCONNU n'est pas un scénario de fiche")
        index: dict[str, Etape] = {}
        for etape in self.steps:
            if etape.id in index:
                raise ValueError(f"étape en double : {etape.id}")
            index[etape.id] = etape
        for etape in self.steps:
            cibles = list((etape.reponses or {}).values()) + ([etape.next] if etape.next else [])
            for cible in cibles:
                # « repli » mène au 141 ; « fiche/etape » est vérifié par le Catalogue.
                if cible == ETAPE_REPLI or "/" in cible:
                    continue
                if cible not in index:
                    raise ValueError(f"étape {etape.id} : la cible « {cible} » n'existe pas")
        if not any(e.fin for e in self.steps):
            raise ValueError("la fiche doit avoir au moins une étape de fin")
        self._index = index
        return self

    @property
    def premiere_etape(self) -> str:
        return self.steps[0].id

    def source_de(self, etape: Etape) -> Source:
        """Source affichée pour une étape : celle de l'étape si elle existe, sinon celle de la fiche."""
        if etape.source is None:
            return self.source.model_copy(update={"page": etape.page if etape.page is not None else self.source.page})
        maj = {k: v for k, v in etape.source.model_dump().items() if v is not None}
        return self.source.model_copy(update=maj)

    def etape(self, step_id: str) -> Etape | None:
        return self._index.get(step_id)


class MessagesSysteme(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    status: Literal["NON_VALIDE", "VALIDE"]
    messages: dict[str, dict[Langue, str]]

    @model_validator(mode="after")
    def _repli_present(self) -> MessagesSysteme:
        if not self.messages.get(ETAPE_REPLI, {}).get(Langue.FR, "").strip():
            raise ValueError("le message « repli » en fr est obligatoire")
        return self


# --------------------------------------------------------------------------- LLM


class Entites(BaseModel):
    """Entités extraites du premier message (NER). Mots du témoin, jamais une consigne."""

    model_config = ConfigDict(extra="ignore")

    mecanisme: str | None = Field(default=None, max_length=120)
    localisation: str | None = Field(default=None, max_length=120)
    symptomes: list[str] = Field(default_factory=list, max_length=8)


class ResultatScenario(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scenario: Scenario
    entites: Entites = Field(default_factory=Entites)


class ResultatReponse(BaseModel):
    model_config = ConfigDict(extra="ignore")

    etiquette: Etiquette


# --------------------------------------------------------------------------- API


class Position(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    precision: float | None = Field(default=None, ge=0, le=100_000)


class DemandeSession(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lang: Langue = Langue.FR
    gps: Position | None = None
    # Décalage horaire du téléphone, en minutes (UTC+1 -> 60), pour l'heure du bilan.
    decalage_minutes: int = Field(default=0, ge=-840, le=840)


class ReponseSession(BaseModel):
    jeton: str
    type_jeton: Literal["Bearer"] = "Bearer"
    expire_dans: int
    session_id: str


class DemandeMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texte: str | None = Field(default=None, max_length=500)
    etiquette: Etiquette | None = None
    lang: Langue | None = None
    gps: Position | None = None

    @model_validator(mode="after")
    def _texte_ou_etiquette(self) -> DemandeMessage:
        if self.etiquette is None and not (self.texte or "").strip():
            raise ValueError("il faut un texte ou une étiquette")
        return self


class Consigne(BaseModel):
    """Ce que l'API envoie au témoin. Le texte est contrôlé contre les fiches avant l'envoi."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    type: Literal["consigne", "repli"]
    scenario: Scenario | None
    step_id: str
    lang: Langue
    texte: str = Field(min_length=1)
    source: Source | None
    page: str | int | None
    version: str
    status: Literal["NON_VALIDE", "VALIDE"]
    question: bool
    reponses: list[Etiquette]
    libelles: dict[Etiquette, str] = Field(default_factory=dict)
    fin: bool


class ReponseMessage(BaseModel):
    consigne: Consigne


class Bilan(BaseModel):
    texte: str
    champs: dict[str, str]
