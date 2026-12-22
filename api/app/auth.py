"""Jetons JWT de session (HS256) et limitation de débit par adresse IP."""

from __future__ import annotations

import threading
import time
import uuid
from collections import deque

import jwt
from fastapi import Request

EMETTEUR = "assistant-secours-ia"


class GestionnaireJetons:
    def __init__(self, secret: str, duree_minutes: int) -> None:
        self._secret = secret
        self.duree_s = duree_minutes * 60

    def emettre(self) -> tuple[str, str]:
        session_id = str(uuid.uuid4())
        maintenant = int(time.time())
        jeton = jwt.encode(
            {"sub": session_id, "iat": maintenant, "exp": maintenant + self.duree_s, "iss": EMETTEUR},
            self._secret,
            algorithm="HS256",
        )
        return jeton, session_id

    def verifier(self, jeton: str) -> str:
        """Renvoie l'identifiant de session. Lève jwt.InvalidTokenError si le jeton est refusé."""
        charge = jwt.decode(
            jeton,
            self._secret,
            algorithms=["HS256"],  # liste fermée : empêche l'attaque « alg: none »
            issuer=EMETTEUR,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
        return charge["sub"]


class LimiteurDebit:
    """Fenêtre glissante en mémoire : au plus `maximum` requêtes par `fenetre_s` et par clé."""

    def __init__(self, maximum: int, fenetre_s: float = 60.0) -> None:
        self.maximum, self.fenetre_s = maximum, fenetre_s
        self._requetes: dict[str, deque[float]] = {}
        self._verrou = threading.Lock()

    def autoriser(self, cle: str) -> bool:
        maintenant = time.monotonic()
        with self._verrou:
            file = self._requetes.setdefault(cle, deque())
            while file and file[0] <= maintenant - self.fenetre_s:
                file.popleft()
            if len(file) >= self.maximum:
                return False
            file.append(maintenant)
            if len(self._requetes) > 10_000:  # nettoyage des IP inactives
                for k in [k for k, f in self._requetes.items() if not f]:
                    del self._requetes[k]
            return True


def ip_client(request: Request, derriere_proxy: bool) -> str:
    """Derrière Caddy, l'IP réelle est dans X-Forwarded-For (Caddy écrase la valeur du client)."""
    if derriere_proxy:
        transmis = request.headers.get("x-forwarded-for", "")
        if transmis:
            return transmis.split(",")[0].strip()
    return request.client.host if request.client else "inconnue"
