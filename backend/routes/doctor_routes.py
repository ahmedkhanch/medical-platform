"""
backend/routes/doctor_routes.py
Routes médecins : annuaire, profil médecin, gestion admin des demandes.
"""

import logging
from typing import Optional, List

from fastapi import APIRouter, HTTPException, Depends, Query
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from ..services.mcp_client   import mcp_client
from ..services.auth_service  import auth_service

logger = logging.getLogger(__name__)
router = APIRouter()
bearer = HTTPBearer()


# ── Dependencies ──────────────────────────────────────────────
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    user = await auth_service.get_current_user(credentials.credentials)
    if not user:
        raise HTTPException(status_code=401, detail="Token invalide ou expiré")
    return user


async def require_admin(user=Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Accès réservé aux administrateurs")
    return user


async def require_doctor(user=Depends(get_current_user)):
    if user.get("role") not in ("doctor", "admin"):
        raise HTTPException(status_code=403, detail="Accès réservé aux médecins")
    return user


# ══════════════════════════════════════════════════════════════
# PYDANTIC SCHEMAS
# ══════════════════════════════════════════════════════════════

class DoctorProfileUpdate(BaseModel):
    description:       Optional[str]        = None
    phone:             Optional[str]         = None
    consultation_fee:  Optional[float]       = None
    clinic_address:    Optional[str]         = None
    district:          Optional[str]         = None
    specialty:         Optional[str]         = None
    languages:         Optional[List[str]]   = None
    accepts_distance:  Optional[bool]        = None
    years_experience:  Optional[int]         = None
    cabinet_images:    Optional[List[str]]   = None
    avatar:            Optional[str]         = None
    is_available:      Optional[bool]        = None   # ✅ new
    working_hours:     Optional[List[dict]]  = None   # ✅ new


class WorkingHoursUpdate(BaseModel):
    hours: List[dict]


class RejectRequest(BaseModel):
    message: Optional[str] = None


# ══════════════════════════════════════════════════════════════
# DIRECTORY ROUTES — /api/directory/*
# ══════════════════════════════════════════════════════════════

@router.get("/directory/search")
async def search_directory(
    q:         str            = Query("",    description="Nom ou spécialité"),
    specialty: Optional[str]  = Query(None),
    district:  Optional[str]  = Query(None),
    type:      Optional[str]  = Query(None),
    lat:       Optional[float] = Query(None),
    lng:       Optional[float] = Query(None),
    radius:    float           = Query(5.0),
    available: Optional[bool]  = Query(None),
    distance:  Optional[bool]  = Query(None),
    page:      int             = Query(1),
    limit:     int             = Query(10),
):
    try:
        return await mcp_client.request(
            capability="directory.search",
            data={
                "query": q, "specialty": specialty, "district": district,
                "type": type, "lat": lat, "lng": lng, "radius_km": radius,
                "available": available, "distance": distance,
                "page": page, "limit": limit,
            },
        )
    except Exception as e:
        logger.error("❌ directory.search : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/directory/professional/{professional_id}")
async def get_professional(professional_id: str):
    try:
        result = await mcp_client.request(
            capability="directory.get_professional",
            data={"professional_id": professional_id},
        )
        if not result or not result.get("success"):
            raise HTTPException(status_code=404, detail="Médecin non trouvé")
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error("❌ directory.get_professional : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/directory/nearby")
async def nearby_healthcare(
    lat:    float              = Query(...),
    lng:    float              = Query(...),
    radius: float              = Query(5.0),
    type:   Optional[List[str]] = Query(None),
):
    try:
        return await mcp_client.request(
            capability="directory.nearby",
            data={"lat": lat, "lng": lng, "radius_km": radius, "types": type},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/directory/pharmacies/garde")
async def pharmacies_garde(
    date: Optional[str]   = Query(None),
    lat:  Optional[float] = Query(None),
    lng:  Optional[float] = Query(None),
):
    try:
        return await mcp_client.request(
            capability="directory.pharmacies_garde",
            data={"date": date, "lat": lat, "lng": lng},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/directory/map")
async def directory_map_data():
    try:
        return await mcp_client.request(capability="directory.export_map", data={})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/directory/facility/{facility_id}")
async def get_facility(facility_id: str):
    try:
        result = await mcp_client.request(
            capability="directory.get_facility",
            data={"facility_id": facility_id},
        )
        if not result:
            raise HTTPException(status_code=404, detail="Établissement non trouvé")
        return result
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/directory/refresh")
async def refresh_directory(_user=Depends(require_admin)):
    try:
        return await mcp_client.request(capability="directory.refresh", data={})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ══════════════════════════════════════════════════════════════
# DOCTOR PROFILE — /api/doctor/*
# ══════════════════════════════════════════════════════════════

@router.put("/doctor/{doctor_id}/profile")
async def update_doctor_profile(
    doctor_id: str,
    data: DoctorProfileUpdate,
    user=Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != doctor_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        return await mcp_client.request(
            capability="doctor.update_profile",
            data={"doctor_id": doctor_id, "updates": data.dict(exclude_none=True)},
        )
    except Exception as e:
        logger.error("❌ doctor.update_profile : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/doctor/{doctor_id}/hours")
async def get_working_hours(doctor_id: str, _user=Depends(get_current_user)):
    try:
        return await mcp_client.request(
            capability="doctor.get_hours",
            data={"doctor_id": doctor_id},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/doctor/{doctor_id}/hours")
async def update_working_hours(
    doctor_id: str,
    data: WorkingHoursUpdate,
    user=Depends(get_current_user),
):
    if user.get("role") != "admin" and user.get("id") != doctor_id:
        raise HTTPException(status_code=403, detail="Accès refusé")
    try:
        return await mcp_client.request(
            capability="doctor.update_hours",
            data={"doctor_id": doctor_id, "hours": data.hours},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ══════════════════════════════════════════════════════════════
# ADMIN — /api/admin/*
# ══════════════════════════════════════════════════════════════

@router.get("/admin/stats")
async def get_admin_stats(_user=Depends(require_admin)):
    from ..services.database import db
    try:
        all_users = await db.search_users(query="", role=None)
        patients  = [u for u in all_users if u.get("role") == "patient"]
        doctors   = [u for u in all_users if u.get("role") == "doctor"
                     and u.get("status") == "active"]
        pending   = await db.get_doctor_requests(status="pending")
        return {
            "total_patients":     len(patients),
            "total_doctors":      len(doctors),
            "pending_requests":   len(pending),
            "total_appointments": 0,
            "today_appointments": 0,
            "active_alerts":      0,
        }
    except Exception as e:
        logger.error("❌ admin.get_stats : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/admin/requests")
async def get_doctor_requests(
    status: Optional[str] = Query(None, description="pending|approved|rejected"),
    _user=Depends(require_admin),
):
    from ..services.database import db
    try:
        requests = await db.get_doctor_requests(status=status)
        clean = []
        for r in requests:
            req = {k: v for k, v in r.items() if k != "password_hash"}
            # ✅ Parse extra_data JSON and merge fields
            extra_data = req.pop("extra_data", None)
            if extra_data:
                try:
                    import json as _json
                    extra = _json.loads(extra_data) if isinstance(extra_data, str) else extra_data
                    req["consultation_fee"] = extra.get("consultation_fee")
                    req["district"]         = extra.get("district")
                    req["languages"]        = extra.get("languages", [])
                    req["accepts_distance"] = extra.get("accepts_distance", False)
                    req["years_experience"] = extra.get("years_experience")
                    req["cabinet_images"]   = extra.get("cabinet_images", [])
                    req["avatar"]           = extra.get("avatar")
                    req["working_hours"]    = extra.get("working_hours", [])
                except Exception:
                    pass
            clean.append(req)
        return {"requests": clean, "total": len(clean)}
    except Exception as e:
        logger.error("❌ get_doctor_requests : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/admin/requests/{request_id}/approve")
async def approve_doctor_request(
    request_id: str,
    _user=Depends(require_admin),
):
    doctor_user = await auth_service.approve_doctor(request_id)
    if not doctor_user:
        raise HTTPException(status_code=404, detail="Demande introuvable")

    from ..services.notification_service import notification_service
    await notification_service.notify_doctor_approved(
        email      = doctor_user["email"],
        first_name = doctor_user["first_name"],
    )

    # ✅ Seed directory with ALL fields
    try:
        await mcp_client.request(
            capability="doctor.update_profile",
            data={
                "doctor_id": doctor_user["id"],
                "updates": {
                    "id":                       doctor_user["id"],
                    "user_id":                  doctor_user["id"],
                    "name":                     f"Dr. {doctor_user['first_name']} {doctor_user['last_name']}",
                    "first_name":               doctor_user["first_name"],
                    "last_name":                doctor_user["last_name"],
                    "email":                    doctor_user["email"],
                    "phone":                    doctor_user.get("phone", ""),
                    "specialty":                doctor_user.get("specialty", ""),
                    "description":              doctor_user.get("description", ""),
                    "license_number":           doctor_user.get("license_number", ""),
                    "clinic_address":           doctor_user.get("clinic_address", ""),
                    "consultation_fee":         doctor_user.get("consultation_fee"),
                    "district":                 doctor_user.get("district"),
                    "languages":                doctor_user.get("languages", []),
                    "accepts_distance_consult": doctor_user.get("accepts_distance", False),
                    "years_experience":         doctor_user.get("years_experience"),
                    "cabinet_images":           doctor_user.get("cabinet_images", []),
                    "avatar":                   doctor_user.get("avatar"),
                    "working_hours":            doctor_user.get("working_hours", []),
                    "is_verified":              True,
                    "is_available":             doctor_user.get("is_available", True),
                    "rating":                   0.0,
                    "review_count":             0,
                    "created_at":               doctor_user.get("created_at", ""),
                }
            },
            timeout=10,
        )
        logger.info("✅ Médecin ajouté à l'annuaire : %s", doctor_user["id"])
    except Exception as e:
        logger.warning("⚠️ Directory seeding failed : %s", e)

    # ✅ Register doctor in appointment agent
    try:
        await mcp_client.request(
            capability="appointment.register_doctor",
            data={
                "id":         doctor_user["id"],
                "first_name": doctor_user["first_name"],
                "last_name":  doctor_user["last_name"],
                "specialty":  doctor_user.get("specialty", ""),
                "phone":      doctor_user.get("phone", ""),
                "email":      doctor_user["email"],
            },
            timeout=10,
        )
        logger.info("✅ Médecin enregistré dans appointment agent : %s", doctor_user["id"])
    except Exception as e:
        logger.warning("⚠️ Appointment agent registration failed : %s", e)

    try:
        result = await mcp_client.request(
            capability="admin.approve_doctor_request",
            data={"request_id": request_id, "doctor_user": doctor_user},
            timeout=10,
        )
    except Exception as e:
        logger.warning("⚠️ MCP approve notification failed : %s", e)
        result = {"success": True}

    logger.info("✅ Demande approuvée : %s → user %s", request_id, doctor_user["id"])
    return {**result, "doctor_id": doctor_user["id"]}


@router.post("/admin/requests/{request_id}/reject")
async def reject_doctor_request(
    request_id: str,
    data: RejectRequest,
    _user=Depends(require_admin),
):
    from ..services.database import db
    request = await db.get_doctor_request(request_id)
    if not request:
        raise HTTPException(status_code=404, detail="Demande introuvable")

    await db.update_doctor_request(request_id, {
        "status":  "rejected",
        "message": data.message,
    })

    from ..services.notification_service import notification_service
    await notification_service.notify_doctor_rejected(
        email      = request["email"],
        first_name = request["first_name"],
        reason     = data.message,
    )

    try:
        await mcp_client.request(
            capability="admin.reject_doctor_request",
            data={"request_id": request_id, "message": data.message},
        )
    except Exception as e:
        logger.warning("⚠️ MCP reject notification failed : %s", e)

    return {"success": True, "request_id": request_id}


@router.get("/admin/doctors")
async def get_all_doctors(
    page:  int           = Query(1),
    limit: int           = Query(20),
    q:     Optional[str] = Query(None),
    _user=Depends(require_admin),
):
    from ..services.database import db
    try:
        doctors = await db.search_users(query=q or "", role="doctor")
        active  = [
            {k: v for k, v in d.items() if k != "password_hash"}
            for d in doctors
            if d.get("status") in ("active", "approved")
        ]

        # ✅ Enrich with directory data (working_hours, consultation_fee, etc.)
        try:
            directory_result = await mcp_client.request(
                capability="directory.search",
                data={"query": "", "radius_km": 999},
                timeout=10,
            )
            directory_map = {
                p["id"]: p
                for p in directory_result.get("results", [])
            }
        except Exception:
            directory_map = {}

        for doctor in active:
            dir_data = directory_map.get(doctor["id"], {})
            doctor["working_hours"]    = dir_data.get("working_hours", [])
            doctor["consultation_fee"] = dir_data.get("consultation_fee",
                                          doctor.get("consultation_fee"))
            doctor["district"]         = dir_data.get("district",
                                          doctor.get("district"))
            doctor["languages"]        = dir_data.get("languages",
                                          doctor.get("languages", []))
            doctor["cabinet_images"]   = dir_data.get("cabinet_images",
                                          doctor.get("cabinet_images", []))
            doctor["avatar"]           = dir_data.get("avatar",
                                          doctor.get("avatar"))
            doctor["rating"]           = dir_data.get("rating", 0.0)
            doctor["review_count"]     = dir_data.get("review_count", 0)
            doctor["is_verified"]      = dir_data.get("is_verified", False)
            doctor["is_available"]     = dir_data.get("is_available", True)
            doctor["accepts_distance_consult"] = dir_data.get(
                "accepts_distance_consult",
                doctor.get("accepts_distance", False)
            )

        total = len(active)
        start = (page - 1) * limit
        paged = active[start:start + limit]
        return {"doctors": paged, "total": total, "page": page, "limit": limit}

    except Exception as e:
        logger.error("❌ get_all_doctors : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/admin/doctors/{doctor_id}/suspend")
async def suspend_doctor(
    doctor_id: str,
    data: RejectRequest,
    _user=Depends(require_admin),
):
    from ..services.database import db
    user = await db.get_user_by_id(doctor_id)
    if not user:
        raise HTTPException(status_code=404, detail="Médecin non trouvé")
    if user.get("role") != "doctor":
        raise HTTPException(status_code=400, detail="Cet utilisateur n'est pas un médecin")

    await db.update_user_status(doctor_id, "suspended")

    try:
        await mcp_client.request(
            capability="doctor.update_profile",
            data={"doctor_id": doctor_id, "updates": {"is_available": False, "status": "suspended"}},
            timeout=10,
        )
    except Exception as e:
        logger.warning("⚠️ Directory suspend failed : %s", e)

    return {"success": True, "doctor_id": doctor_id, "status": "suspended"}


@router.post("/admin/doctors/{doctor_id}/unsuspend")
async def unsuspend_doctor(
    doctor_id: str,
    _user=Depends(require_admin),
):
    from ..services.database import db
    user = await db.get_user_by_id(doctor_id)
    if not user:
        raise HTTPException(status_code=404, detail="Médecin non trouvé")
    if user.get("role") != "doctor":
        raise HTTPException(status_code=400, detail="Cet utilisateur n'est pas un médecin")

    await db.update_user_status(doctor_id, "active")

    try:
        await mcp_client.request(
            capability="doctor.update_profile",
            data={"doctor_id": doctor_id, "updates": {"is_available": True, "status": "active"}},
            timeout=10,
        )
    except Exception as e:
        logger.warning("⚠️ Directory unsuspend failed : %s", e)

    return {"success": True, "doctor_id": doctor_id, "status": "active"}