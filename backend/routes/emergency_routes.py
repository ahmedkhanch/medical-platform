"""
backend/routes/emergency_routes.py
Routes alertes épidémiologiques et urgences.

Source : epidemic_alert_agent/routes.py
         (Blueprint Flask → FastAPI Router, même logique)

Corrections appliquées :
  - Blueprint Flask → APIRouter FastAPI
  - AlertLevel validé proprement (KeyError → 422)
  - datetime importé en haut du fichier
  - Agents initialisés via le service MCP (plus d'import direct)
"""

import logging
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from ..services.mcp_client   import mcp_client
from ..services.auth_service  import auth_service

logger = logging.getLogger(__name__)
router = APIRouter()
bearer = HTTPBearer(auto_error=False)   # auto_error=False → routes publiques acceptées

# Niveaux d'alerte valides (miroir de AlertLevel dans epidemic_alert_agent)
VALID_LEVELS = ("INFO", "WARNING", "ALERT", "CRITICAL")


# ── Dépendance JWT optionnelle ────────────────────────────────
async def get_optional_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    """Certaines routes urgence sont publiques — JWT optionnel."""
    if not credentials:
        return None
    return await auth_service.get_current_user(credentials.credentials)


# ══════════════════════════════════════════════════════════════
# ROUTES
# ══════════════════════════════════════════════════════════════

@router.get("/bulletin")
async def get_health_bulletin():
    """
    Bulletin sanitaire pour Sfax.
    Route publique — appelé par adminService.ts → getHealthBulletin()
    """
    try:
        result = await mcp_client.request(
            capability="epidemic.get_bulletin",
            data={"region": "Sfax"},
        )
        return {
            "success":   True,
            "bulletin":  result.get("bulletin", ""),
            "region":    "Sfax",
            "timestamp": datetime.now().isoformat(),
        }
    except Exception as e:
        logger.error("❌ epidemic.get_bulletin : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/alerts")
async def get_alerts(
    min_level: str = Query("INFO", description="INFO | WARNING | ALERT | CRITICAL"),
):
    """
    Alertes actives filtrées par niveau minimum.
    Appelé par : adminService.ts → getActiveAlerts()

    Correction : l'original passait un str brut à l'agent qui attendait
    un AlertLevel enum → TypeError silencieux. Maintenant validé ici.
    """
    level = min_level.upper()
    if level not in VALID_LEVELS:
        raise HTTPException(
            status_code=422,
            detail=f"Niveau invalide : '{level}'. Valeurs acceptées : {list(VALID_LEVELS)}",
        )
    try:
        result = await mcp_client.request(
            capability="epidemic.get_alerts",
            data={"min_level": level, "region": "Sfax"},
        )
        alerts = result.get("alerts", [])
        return {"success": True, "alerts": alerts, "count": len(alerts)}
    except Exception as e:
        logger.error("❌ epidemic.get_alerts : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/campaigns")
async def get_vaccination_campaigns():
    """Campagnes de vaccination en cours à Sfax."""
    try:
        result = await mcp_client.request(
            capability="epidemic.get_campaigns",
            data={"region": "Sfax"},
        )
        return {"success": True, "campaigns": result.get("campaigns", [])}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/risk")
async def get_epidemic_risk():
    """Niveau de risque épidémique global pour Sfax."""
    try:
        return await mcp_client.request(
            capability="epidemic.get_risk_level",
            data={"region": "Sfax"},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/patient/{patient_id}/alerts")
async def get_patient_alerts(
    patient_id: str,
    _user=Depends(get_optional_user),
):
    """Alertes personnalisées pour un patient spécifique."""
    try:
        result = await mcp_client.request(
            capability="epidemic.get_patient_alerts",
            data={"patient_id": patient_id},
        )
        return {
            "success":    True,
            "patient_id": patient_id,
            "alerts":     result.get("alerts", []),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))