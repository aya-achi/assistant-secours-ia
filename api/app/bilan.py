"""Bilan secouriste généré par un modèle de texte fixe, jamais par le LLM.

Le témoin le lit au médecin régulateur du 141 ou à l'équipe ambulancière.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .schemas import Bilan, Position

NOMS_SCENARIO = {
    "arret_cardiaque": "arrêt cardiaque",
    "etouffement": "étouffement",
    "hemorragie_externe": "hémorragie externe",
    "brulure": "brûlure",
    "inconscience": "inconscience",
    "avc": "AVC",
}
VALEURS = {
    "OUI": "oui",
    "NON": "non",
    "RESPIRE": "respire normalement",
    "NE_RESPIRE_PAS": "ne respire pas normalement",
    "SAIGNE": "saigne",
}
NON_RENSEIGNE = "non renseigné"


def _heure(moment: datetime, decalage_minutes: int) -> str:
    local = moment.astimezone(timezone(timedelta(minutes=decalage_minutes)))
    return local.strftime("%H:%M (%d/%m/%Y)")


def generer_bilan(
    etat: dict,
    debut: datetime,
    decalage_minutes: int = 0,
    gps: Position | None = None,
    maintenant: datetime | None = None,
) -> Bilan:
    maintenant = maintenant or datetime.now(timezone.utc)
    reponses = etat.get("bilan") or {}
    entites = etat.get("entites") or {}
    scenario = etat.get("scenario")
    initial = etat.get("scenario_initial")
    origine = f", au départ : {NOMS_SCENARIO[initial]}" if initial in NOMS_SCENARIO and initial != scenario else ""

    champs = {
        "situation": NOMS_SCENARIO.get(scenario, "non identifiée") + (f" (classement automatique{origine})" if scenario in NOMS_SCENARIO else ""),
        "conscience": VALEURS.get(reponses.get("conscience"), NON_RENSEIGNE),
        "respiration": VALEURS.get(reponses.get("respiration"), NON_RENSEIGNE),
        "saignement": VALEURS.get(reponses.get("saignement"), NON_RENSEIGNE),
        "mecanisme": entites.get("mecanisme") or NON_RENSEIGNE,
        "localisation": entites.get("localisation") or NON_RENSEIGNE,
        "symptomes": ", ".join(entites.get("symptomes") or []) or NON_RENSEIGNE,
        "gps": (
            f"{gps.lat:.5f}, {gps.lon:.5f}" + (f" (précision {gps.precision:.0f} m)" if gps.precision is not None else "")
            if gps
            else "non disponible"
        ),
        "debut": _heure(debut, decalage_minutes),
        "duree": f"{max(0, int((maintenant - debut).total_seconds() // 60))} min",
    }
    texte = "\n".join(
        [
            "BILAN SECOURISTE",
            f"Début de l'intervention : {champs['debut']}, il y a {champs['duree']}",
            f"Position GPS : {champs['gps']}",
            f"Situation : {champs['situation']}",
            f"Conscience : {champs['conscience']}",
            f"Respiration : {champs['respiration']}",
            f"Saignement : {champs['saignement']}",
            f"Mécanisme : {champs['mecanisme']}",
            f"Localisation : {champs['localisation']}",
            f"Signes décrits : {champs['symptomes']}",
            "Bilan établi à partir des réponses du témoin.",
        ]
    )
    return Bilan(texte=texte, champs=champs)
