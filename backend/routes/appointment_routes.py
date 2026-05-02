"""
backend/routes/appointment_routes.py
Routes rendez-vous médicaux.

Source : api_gateway/api/routes/appointments.py (remappé — même contenu,
         préfixe /api/appointments monté dans app.py)

Corrections appliquées :
  - Modèles Pydantic pour les body POST (plus de dict nu)
  - date validée avec regex YYYY-MM-DD
  - cancel_data avec Body(default_factory=CancelRequest)
  - logger.error() dans chaque except
"""

import re
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Body, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, validator

from ..services.mcp_client   import mcp_client
from ..services.auth_service  import auth_service
from ..services.notification_service import notification_service

logger  = logging.getLogger(__name__)
router  = APIRouter()
bearer  = HTTPBearer()

_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_TIME_RE = re.compile(r'^\d{2}:\d{2}$')


def _validate_date(date: str, field: str = "date") -> str:
    if not _DATE_RE.match(date):
        raise HTTPException(
            status_code=422,
            detail=f"Format de {field} invalide — attendu YYYY-MM-DD",
        )
    return date


# ── Dépendance JWT ────────────────────────────────────────────
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    user = await auth_service.get_current_user(credentials.credentials)
    if not user:
        raise HTTPException(status_code=401, detail="Token invalide ou expiré")
    return user


# ══════════════════════════════════════════════════════════════
# SCHÉMAS PYDANTIC
# ══════════════════════════════════════════════════════════════

class AppointmentCreate(BaseModel):
    doctor_id:        str
    doctor_first_name: Optional[str] = None  # From frontend to preserve doctor name
    doctor_last_name:  Optional[str] = None  # From frontend to preserve doctor name
    patient_first_name: Optional[str] = None  # From frontend to preserve patient name
    patient_last_name:  Optional[str] = None  # From frontend to preserve patient name
    date:             str
    time:             str
    method:           str   # in_person | distance | consultation | teleconsultation
    contact_mode:     str   # call | message | video | in_person | phone
    share_data:       bool = False
    notes:            Optional[str] = None

    @validator("date")
    def validate_date(cls, v):
        if not _DATE_RE.match(v):
            raise ValueError("Format date invalide — attendu YYYY-MM-DD")
        return v

    @validator("time")
    def validate_time(cls, v):
        if not _TIME_RE.match(v):
            raise ValueError("Format heure invalide — attendu HH:MM")
        return v

    @validator("method")
    def validate_method(cls, v):
        allowed = ("in_person", "distance", "consultation", "teleconsultation")
        if v not in allowed:
            raise ValueError(f"method doit être l'un de : {', '.join(allowed)}")
        return v

    @validator("contact_mode")
    def validate_contact(cls, v):
        allowed = ("call", "message", "video", "in_person", "phone")
        if v not in allowed:
            raise ValueError(f"contact_mode doit être l'un de : {', '.join(allowed)}")
        return v


class CancelRequest(BaseModel):
    reason: Optional[str] = None


class ConfirmRequest(BaseModel):
    doctor_notes: Optional[str] = None


# ══════════════════════════════════════════════════════════════
# ROUTES
# ══════════════════════════════════════════════════════════════

@router.post("/")
async def create_appointment(
    data: AppointmentCreate,
    user=Depends(get_current_user),
):
    """
    Crée un rendez-vous.
    Appelé par : appointmentService.ts → book()
    """
    try:
        result = await mcp_client.request(
            capability="appointment.create",
            data={**data.dict(), "patient_id": user["id"]},
        )
        # If result is an error dict, return as-is
        if isinstance(result, dict) and result.get('error'):
            raise HTTPException(status_code=400, detail=result['error'])
        
        # Wrap appointment in data field for consistency
        appointment_response = {
            "data": result if isinstance(result, dict) else result
        }
        
        # Notifier le médecin
        await notification_service.notify_new_appointment(result)
        return appointment_response
    except HTTPException:
        raise
    except Exception as e:
        logger.error("❌ appointment.create : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/patient/{patient_id}")
async def get_patient_appointments(
    patient_id: str,
    _user=Depends(get_current_user),
):
    """
    Liste des RDV d'un patient.
    Appelé par : appointmentService.ts → getPatientAppointments()
    """
    try:
        return await mcp_client.request(
            capability="appointment.get_by_patient",
            data={"patient_id": patient_id},
        )
    except Exception as e:
        logger.error("❌ appointment.get_by_patient : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/doctor/{doctor_id}")
async def get_doctor_appointments(
    doctor_id: str,
    date: Optional[str] = Query(None, description="Filtre par date YYYY-MM-DD"),
    _user=Depends(get_current_user),
):
    """
    Liste des RDV d'un médecin, optionnellement filtrés par date.
    Appelé par : appointmentService.ts → getDoctorAppointments()
    """
    if date:
        _validate_date(date)
    try:
        return await mcp_client.request(
            capability="appointment.get_by_doctor",
            data={"doctor_id": doctor_id, "date": date},
        )
    except Exception as e:
        logger.error("❌ appointment.get_by_doctor : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/available")
async def get_available_slots(
    doctor_id: str = Query(..., description="ID du médecin"),
    date:      str = Query(..., description="Date YYYY-MM-DD"),
    _user=Depends(get_current_user),
):
    """
    Créneaux disponibles pour un médecin à une date.
    Appelé par : appointmentService.ts → getAvailableSlots()
    """
    _validate_date(date)
    try:
        return await mcp_client.request(
            capability="appointment.available_slots",
            data={"doctor_id": doctor_id, "date": date},
        )
    except Exception as e:
        logger.error("❌ appointment.available_slots : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{appointment_id}/cancel")
async def cancel_appointment(
    appointment_id: str,
    cancel_data: CancelRequest = Body(default_factory=CancelRequest),
    user=Depends(get_current_user),
):
    """
    Annule un rendez-vous.
    Appelé par : appointmentService.ts → cancel()
    """
    try:
        result = await mcp_client.request(
            capability="appointment.cancel",
            data={
                "appointment_id": appointment_id,
                "reason":         cancel_data.reason,
                "cancelled_by":   user["id"],
            },
        )
        await notification_service.notify_appointment_cancelled(appointment_id, cancel_data.reason)
        return result
    except Exception as e:
        logger.error("❌ appointment.cancel : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{appointment_id}/confirm")
async def confirm_appointment(
    appointment_id: str,
    data: ConfirmRequest = Body(default_factory=ConfirmRequest),
    _user=Depends(get_current_user),
):
    """
    Confirme un rendez-vous (médecin).
    Appelé par : appointmentService.ts → confirm()
    """
    try:
        result = await mcp_client.request(
            capability="appointment.confirm",
            data={"appointment_id": appointment_id, "doctor_notes": data.doctor_notes},
        )
        await notification_service.notify_appointment_confirmed(appointment_id)
        return result
    except Exception as e:
        logger.error("❌ appointment.confirm : %s", e)
        raise HTTPException(status_code=500, detail=str(e))