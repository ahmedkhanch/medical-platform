"""
backend/routes/patient_routes.py
Routes CRUD patients + carnet médical.
"""

import json
import logging
from typing import Optional, Dict, Any

from fastapi import APIRouter, HTTPException, Depends, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr, validator

from ..services.mcp_client   import mcp_client
from ..services.auth_service import auth_service

logger = logging.getLogger(__name__)
router = APIRouter()
bearer = HTTPBearer()


# ── JWT dependency ────────────────────────────────────────────
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    user = await auth_service.get_current_user(credentials.credentials)
    if not user:
        raise HTTPException(status_code=401, detail="Token invalide ou expiré")
    return user


# ══════════════════════════════════════════════════════════════
# PYDANTIC SCHEMAS
# ══════════════════════════════════════════════════════════════

class AddressData(BaseModel):
    street: Optional[str] = None
    district: Optional[str] = None
    city: Optional[str] = None
    postalCode: Optional[str] = None


class PatientCreate(BaseModel):
    first_name:  str
    last_name:   str
    birth_date:  str
    gender:      str
    phone:       str
    email:       EmailStr
    address:     Optional[AddressData] = None
    national_id: Optional[str] = None

    @validator("gender")
    def validate_gender(cls, v):
        if v.lower() not in ("male", "female", "m", "f"):
            raise ValueError("gender doit être 'male' ou 'female'")
        return v.lower()


class PatientUpdate(BaseModel):
    phone:      Optional[str]      = None
    email:      Optional[EmailStr] = None
    address:    Optional[AddressData] = None
    first_name: Optional[str]      = None
    last_name:  Optional[str]      = None


class AllergyData(BaseModel):
    name:     str
    severity: Optional[str] = "mild"   # mild | moderate | severe
    notes:    Optional[str] = None


class TreatmentData(BaseModel):
    name:       str
    dosage:     Optional[str] = None
    frequency:  Optional[str] = None
    since:      Optional[str] = None   # displayed as 'since' in Swagger
    until:      Optional[str] = None   # displayed as 'until' in Swagger
    notes:      Optional[str] = None


class VaccinationData(BaseModel):
    name:     str                      # displayed as 'name' in Swagger
    date:     str
    batch:    Optional[str] = None     # stored in notes
    next_due: Optional[str] = None     # displayed as 'next_due' in Swagger


class HealthMeasureData(BaseModel):
    type:  str    # blood_pressure | weight | height | blood_sugar | temperature | pulse
    value: str
    unit:  str
    date:  str    # displayed as 'date' in Swagger


class DiseaseData(BaseModel):
    name:           str
    diagnosed_date: Optional[str] = None   # displayed as 'diagnosed_date' in Swagger
    treatment:      Optional[str] = None
    notes:          Optional[str] = None


class OperationData(BaseModel):
    name:     str
    date:     str
    hospital: Optional[str] = None
    surgeon:  Optional[str] = None
    notes:    Optional[str] = None


# ══════════════════════════════════════════════════════════════
# PROFILE ROUTES
# ══════════════════════════════════════════════════════════════

@router.post("/profile")
async def create_patient_profile(
    data: PatientCreate,
    _user = Depends(get_current_user),
):
    """Crée un profil patient via le PatientAgent MCP."""
    try:
        return await mcp_client.request(
            capability="patient.create",
            data=data.dict(),
        )
    except Exception as e:
        logger.error("❌ patient.create : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/search")
async def search_patients(
    q: str = Query("", description="Nom, email ou téléphone"),
    _user = Depends(get_current_user),
):
    try:
        return await mcp_client.request(
            capability="patient.search",
            data={"query": q},
        )
    except Exception as e:
        logger.error("❌ patient.search : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{patient_id}")
async def get_patient(
    patient_id: str,
    user = Depends(get_current_user),
):
    """Profil complet d'un patient."""
    # Allow: admins, patients viewing own profile, doctors viewing any patient
    if user.get("role") not in ("admin", "doctor") and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        result = await mcp_client.request(
            capability="patient.get",
            data={"patient_id": patient_id},
        )
        if not result:
            raise HTTPException(status_code=404, detail="Profil non trouvé")
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("❌ patient.get : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/{patient_id}")
async def update_patient(
    patient_id: str,
    updates: PatientUpdate,
    user = Depends(get_current_user),
):
    """Mise à jour partielle du profil patient."""
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        update_dict = updates.dict(exclude_none=True)
        # Convert address object to JSON string if present
        if 'address' in update_dict and update_dict['address'] is not None:
            update_dict['address'] = json.dumps(update_dict['address'])
        
        return await mcp_client.request(
            capability="patient.update",
            data={
                "patient_id": patient_id,
                "updates":    update_dict,
            },
        )
    except Exception as e:
        logger.error("❌ patient.update : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{patient_id}/summary")
async def get_patient_summary(
    patient_id: str,
    user = Depends(get_current_user),
):
    if user.get("role") not in ("admin", "doctor") and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        return await mcp_client.request(
            capability="patient.get_medical_history",
            data={"patient_id": patient_id},
        )
    except Exception as e:
        logger.error("❌ patient.get_medical_history : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{patient_id}/export")
async def export_patient_data(
    patient_id: str,
    format: str = Query("json", description="json ou pdf"),
    user = Depends(get_current_user),
):
    if user.get("role") not in ("admin", "doctor") and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    if format not in ("json", "pdf"):
        raise HTTPException(status_code=422, detail="format doit être 'json' ou 'pdf'")
    if format == "pdf":
        raise HTTPException(status_code=501, detail="Export PDF non encore implémenté")
    try:
        return await mcp_client.request(
            capability="patient.export",
            data={"patient_id": patient_id, "format": format},
        )
    except Exception as e:
        logger.error("❌ patient.export : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


# ══════════════════════════════════════════════════════════════
# MEDICAL RECORD
# ══════════════════════════════════════════════════════════════

@router.post("/{patient_id}/allergy")
async def add_allergy(
    patient_id: str,
    data: AllergyData,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        return await mcp_client.request(
            capability="patient.add_allergy",
            data={"patient_id": patient_id, "allergy": data.dict()},
        )
    except Exception as e:
        logger.error("❌ patient.add_allergy : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/{patient_id}/allergy/{allergy_id}")
async def remove_allergy(
    patient_id: str,
    allergy_id: str,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        return await mcp_client.request(
            capability="patient.remove_allergy",
            data={"patient_id": patient_id, "allergy_id": allergy_id},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{patient_id}/treatment")
async def add_treatment(
    patient_id: str,
    data: TreatmentData,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        # ✅ normalize: since→start_date, until→end_date
        treatment = {
            "name":       data.name,
            "dosage":     data.dosage,
            "frequency":  data.frequency,
            "start_date": data.since,   # renamed to match DB
            "end_date":   data.until,   # renamed to match DB
            "notes":      data.notes,
        }
        return await mcp_client.request(
            capability="patient.add_treatment",
            data={"patient_id": patient_id, "treatment": treatment},
        )
    except Exception as e:
        logger.error("❌ patient.add_treatment : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{patient_id}/vaccination")
async def add_vaccination(
    patient_id: str,
    data: VaccinationData,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        # ✅ normalize: name→vaccine, next_due→next_dose, batch→notes
        notes = data.notes if hasattr(data, "notes") and data.notes else None
        if data.batch:
            notes = f"Batch: {data.batch}" + (f" — {notes}" if notes else "")

        vaccination = {
            "vaccine":   data.name,       # renamed to match DB
            "date":      data.date,
            "next_dose": data.next_due,   # renamed to match DB
            "notes":     notes,
        }
        return await mcp_client.request(
            capability="patient.add_vaccination",
            data={"patient_id": patient_id, "vaccination": vaccination},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{patient_id}/measure")
async def add_health_measure(
    patient_id: str,
    data: HealthMeasureData,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        # ✅ normalize: date→measured_at
        measure = {
            "type":        data.type,
            "value":       data.value,
            "unit":        data.unit,
            "measured_at": data.date,   # renamed to match DB
        }
        return await mcp_client.request(
            capability="patient.add_measure",
            data={"patient_id": patient_id, "measure": measure},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{patient_id}/disease")
async def add_disease(
    patient_id: str,
    data: DiseaseData,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        # ✅ normalize: diagnosed_date→diagnosed_at, treatment→notes
        notes = data.notes
        if data.treatment:
            notes = f"Treatment: {data.treatment}" + (f" — {notes}" if notes else "")

        disease = {
            "name":          data.name,
            "diagnosed_at":  data.diagnosed_date,   # renamed to match DB
            "notes":         notes,
        }
        return await mcp_client.request(
            capability="patient.add_disease",
            data={"patient_id": patient_id, "disease": disease},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{patient_id}/operation")
async def add_operation(
    patient_id: str,
    data: OperationData,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        return await mcp_client.request(
            capability="patient.add_operation",
            data={"patient_id": patient_id, "operation": data.dict()},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{patient_id}/alerts/vaccination")
async def get_vaccination_alerts(
    patient_id: str,
    user = Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != patient_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        return await mcp_client.request(
            capability="patient.vaccination_alerts",
            data={"patient_id": patient_id},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))