"""Application FastAPI : routes, authentification, limitation de débit, assemblage des composants.

Routes (toutes sous /api) :
    POST /api/session     ouvre une session, renvoie un JWT          (sans jeton, débit limité)
    GET  /api/health      état du service                            (sans jeton)
    GET  /api/auth/check  appelée par Caddy (forward_auth)           (jeton + débit)
    POST /api/message     message ou bouton du témoin -> consigne    (jeton)
    POST /api/position    position GPS reçue après l'ouverture       (jeton)
    GET  /api/bilan       bilan secouriste                           (jeton)
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

import jwt
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.staticfiles import StaticFiles

from .auth import GestionnaireJetons, LimiteurDebit, ip_client
from .bilan import generer_bilan
from .config import Settings
from .fiches import Catalogue
from .graph import construire_graphe
from .guardrails import MasqueurPII, nettoyer_entree
from .llm import Classifieur, creer_classifieur
from .schemas import Bilan, Consigne, DemandeMessage, DemandeSession, Langue, Position, ReponseMessage, ReponseSession
from .similarite import ClassifieurSimilarite, IndexExemples, charger_exemples
from .store import Embeddeur, EmbeddeurOllama, EmbeddeurSimule, StoreFiches, creer_client

log = logging.getLogger("secours")

EN_TETES_SECURITE = {
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "geolocation=(self), microphone=(self), camera=()",
}


@dataclass
class MetaSession:
    debut: datetime
    expire: float
    lang: Langue
    decalage_minutes: int
    gps: Position | None = None
    verrou: threading.Lock = field(default_factory=threading.Lock)


def creer_app(
    settings: Settings | None = None,
    llm: Classifieur | None = None,
    store: StoreFiches | None = None,
    embeddeur: Embeddeur | None = None,
    masqueur: MasqueurPII | None = None,
) -> FastAPI:
    settings = settings or Settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    catalogue = Catalogue.charger(settings.fiches_dir)
    if store is None:
        embeddeur = embeddeur or (
            EmbeddeurSimule()
            if settings.llm_mode == "simule"
            else EmbeddeurOllama(settings.ollama_url, settings.embed_model, timeout=300)
        )
        store = StoreFiches(creer_client(settings.qdrant_url), embeddeur)
    try:
        if store.est_vide():
            store.ingerer(catalogue)
    except Exception as erreur:  # Qdrant ou Ollama pas prêt : l'API démarre quand même (repli 141)
        log.error("ingestion au démarrage impossible (%s) : lancer scripts/ingest.py", erreur)

    if llm is None:
        llm = creer_classifieur(settings.llm_mode, settings.ollama_url, settings.llm_model, settings.llm_timeout)
        if settings.llm_mode == "ollama" and settings.methode_scenario == "similarite":
            index = IndexExemples(store.client, store.embeddeur)
            try:
                if index.est_vide():
                    index.ingerer(charger_exemples(settings.fiches_dir))
            except Exception as erreur:
                log.error("ingestion des exemples impossible (%s) : lancer scripts/ingest.py", erreur)
            llm = ClassifieurSimilarite(index, settings.seuil_similarite, reponses=llm)
    masqueur = masqueur or MasqueurPII()
    graphe = construire_graphe(catalogue, store, llm)
    jetons = GestionnaireJetons(settings.jwt_secret.get_secret_value(), settings.jwt_duree_minutes)
    debit_general = LimiteurDebit(settings.debit_par_minute)
    debit_session = LimiteurDebit(settings.debit_session_par_minute)
    sessions: dict[str, MetaSession] = {}
    verrou_sessions = threading.Lock()

    app = FastAPI(title="Assistant Secours IA", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.catalogue, app.state.store, app.state.graphe = catalogue, store, graphe
    app.state.masqueur, app.state.settings = masqueur, settings
    log.info("mode LLM : %s ; masquage : %s ; fiches : %s", settings.llm_mode, masqueur.moteur, ", ".join(f.value for f in catalogue.fiches))

    # ------------------------------------------------------------------ dépendances
    def limiter(limiteur: LimiteurDebit, request: Request) -> None:
        if not limiteur.autoriser(ip_client(request, settings.derriere_proxy)):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Trop de requêtes", headers={"Retry-After": "60"})

    def session_valide(request: Request) -> str:
        entete = request.headers.get("authorization", "")
        if not entete.lower().startswith("bearer "):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton requis", headers={"WWW-Authenticate": "Bearer"})
        try:
            session_id = jetons.verifier(entete[7:].strip())
        except jwt.InvalidTokenError:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton invalide", headers={"WWW-Authenticate": "Bearer"}) from None
        if session_id not in sessions:  # API redémarrée : la PWA rouvre une session
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expirée", headers={"WWW-Authenticate": "Bearer"})
        return session_id

    def route_protegee(request: Request) -> str:
        # Derrière Caddy, le débit est déjà compté par /api/auth/check : on ne le compte pas deux fois.
        if not settings.derriere_proxy:
            limiter(debit_general, request)
        return session_valide(request)

    # ------------------------------------------------------------------ routes
    routes = APIRouter(prefix="/api")

    @routes.get("/health")
    def sante() -> dict:
        try:
            pret = not store.est_vide()
        except Exception:
            pret = False
        return {"status": "ok", "mode": settings.llm_mode, "fiches_ingerees": pret, "masquage": masqueur.moteur}

    @routes.get("/auth/check", status_code=204)
    def auth_check(request: Request) -> Response:
        limiter(debit_general, request)
        session_valide(request)
        return Response(status_code=204)

    @routes.post("/session", response_model=ReponseSession)
    def ouvrir_session(demande: DemandeSession, request: Request) -> ReponseSession:
        limiter(debit_session, request)
        jeton, session_id = jetons.emettre()
        maintenant = time.time()
        with verrou_sessions:
            for sid in [s for s, m in sessions.items() if m.expire < maintenant]:
                del sessions[sid]
            sessions[session_id] = MetaSession(
                debut=datetime.now(timezone.utc),
                expire=maintenant + jetons.duree_s,
                lang=demande.lang,
                decalage_minutes=demande.decalage_minutes,
                gps=demande.gps,
            )
        return ReponseSession(jeton=jeton, expire_dans=jetons.duree_s, session_id=session_id)

    @routes.post("/message", response_model=ReponseMessage)
    def message(demande: DemandeMessage, session_id: str = Depends(route_protegee)) -> ReponseMessage:
        meta = sessions[session_id]
        if demande.lang:
            meta.lang = demande.lang
        if demande.gps:
            meta.gps = demande.gps
        entree = masqueur.masquer(nettoyer_entree(demande.texte)) if demande.texte else ""
        with meta.verrou:  # un seul tour de graphe à la fois par session
            etat = graphe.invoke(
                {"entree": entree, "etiquette": demande.etiquette.value if demande.etiquette else None, "lang": meta.lang.value},
                {"configurable": {"thread_id": session_id}},
            )
        return ReponseMessage(consigne=Consigne.model_validate(etat["sortie"]))

    @routes.post("/position", status_code=204)
    def position(gps: Position, session_id: str = Depends(route_protegee)) -> Response:
        sessions[session_id].gps = gps
        return Response(status_code=204)

    @routes.get("/bilan", response_model=Bilan)
    def bilan(session_id: str = Depends(route_protegee)) -> Bilan:
        meta = sessions[session_id]
        instantane = graphe.get_state({"configurable": {"thread_id": session_id}})
        return generer_bilan(instantane.values or {}, meta.debut, meta.decalage_minutes, meta.gps)

    app.include_router(routes)

    # ------------------------------------------------------------------ PWA (mode local, sans Caddy)
    if settings.frontend_dir:

        @app.middleware("http")
        async def en_tetes(request: Request, call_next):
            reponse = await call_next(request)
            reponse.headers.update(EN_TETES_SECURITE)
            if not request.url.path.startswith("/api/"):
                reponse.headers["Cache-Control"] = "no-cache"  # revalidation : jamais d'interface périmée
            return reponse

        app.mount("/", StaticFiles(directory=settings.frontend_dir, html=True), name="pwa")

    return app
