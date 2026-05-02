"""
backend/routes/auth_routes.py
Routes d'authentification : login, register, refresh, logout,
mot de passe oublié / réinitialisation.

Ce fichier était ABSENT du document fourni — créé intégralement.
Il reçoit les appels de src/services/authService.ts côté mobile.
"""

import logging
from typing import Optional
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel, EmailStr, validator

from ..services.auth_service        import auth_service
from ..services.database            import db
from ..services.notification_service import notification_service

logger = logging.getLogger(__name__)
router = APIRouter()
bearer = HTTPBearer(auto_error=False)


# ══════════════════════════════════════════════════════════════
# SCHÉMAS PYDANTIC
# ══════════════════════════════════════════════════════════════

class LoginRequest(BaseModel):
    email:    EmailStr
    password: str
    role:     Optional[str] = None   # 'patient' | 'doctor' | 'admin'

    @validator("role")
    def validate_role(cls, v):
        if v and v not in ("patient", "doctor", "admin"):
            raise ValueError("role doit être 'patient', 'doctor' ou 'admin'")
        return v


class RegisterPatientRequest(BaseModel):
    first_name:  str
    last_name:   str
    email:       EmailStr
    password:    str
    phone:       str
    birth_date:  str          # YYYY-MM-DD
    gender:      str          # 'male' | 'female'
    address:     Optional[str] = None
    national_id: Optional[str] = None

    @validator("password")
    def password_strength(cls, v):
        if len(v) < 8:
            raise ValueError("Le mot de passe doit contenir au moins 8 caractères")
        return v

    @validator("gender")
    def validate_gender(cls, v):
        if v not in ("male", "female"):
            raise ValueError("gender doit être 'male' ou 'female'")
        return v


class RegisterDoctorRequest(BaseModel):
    first_name:       str
    last_name:        str
    email:            EmailStr
    password:         str
    phone:            str
    specialty:        str
    license_number:   str
    clinic_address:   str
    description:      Optional[str]       = None
    consultation_fee: Optional[float]     = None
    district:         Optional[str]       = None
    languages:        Optional[List[str]] = None
    accepts_distance: Optional[bool]      = None
    years_experience: Optional[int]       = None
    cabinet_images:   Optional[List[str]] = None
    avatar:           Optional[str]       = None
    working_hours:    Optional[List[dict]] = None  # ✅ shown in Swagger
    is_available:     Optional[bool]       = True  # ✅ shown in Swagger


    @validator("password")
    def password_strength(cls, v):
        if len(v) < 8:
            raise ValueError("Le mot de passe doit contenir au moins 8 caractères")
        return v

class RefreshRequest(BaseModel):
    refresh_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token:    str
    password: str

    @validator("password")
    def password_strength(cls, v):
        if len(v) < 8:
            raise ValueError("Le mot de passe doit contenir au moins 8 caractères")
        return v


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


# ══════════════════════════════════════════════════════════════
# ROUTES
# ══════════════════════════════════════════════════════════════

@router.post("/login")
async def login(data: LoginRequest):
    """
    Connexion patient / médecin / admin.
    Appelé par : authService.ts → api.post('/api/auth/login')
    Retourne   : { user, tokens: { accessToken, refreshToken, expiresIn } }
    """
    user = await auth_service.authenticate(
        email    = data.email,
        password = data.password,
        role     = data.role,
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email ou mot de passe incorrect",
        )

    tokens = auth_service.create_tokens(user)
    logger.info("✅ Login : %s (%s)", user["email"], user["role"])

    return {"user": user, "tokens": tokens}


@router.post("/register/patient", status_code=status.HTTP_201_CREATED)
async def register_patient(data: RegisterPatientRequest):
    """
    Inscription patient → connexion automatique.
    Appelé par : authService.ts → api.post('/api/auth/register/patient')
    Retourne   : { user, tokens }
    """
    # Vérifier unicité email
    if await db.user_exists(data.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Un compte existe déjà avec cet email",
        )

    user = await auth_service.create_patient(data.dict())
    tokens = auth_service.create_tokens(user)

    # Notification de bienvenue
    await notification_service.send_welcome_email(user["email"], user["first_name"])

    logger.info("✅ Nouveau patient : %s", data.email)
    return {"user": user, "tokens": tokens}


@router.post("/register/doctor", status_code=status.HTTP_201_CREATED)
async def register_doctor(data: RegisterDoctorRequest):
    """
    Inscription médecin → crée une DoctorRequest (pending).
    PAS de connexion automatique — le médecin attend la validation admin.
    Appelé par : authService.ts → api.post('/api/auth/register/doctor')
    Retourne   : { message, request_id }
    """
    # Validate required fields
    if not data.first_name.strip():
        raise HTTPException(status_code=422, detail="first_name is required")
    if not data.last_name.strip():
        raise HTTPException(status_code=422, detail="last_name is required")
    if not data.phone.strip():
        raise HTTPException(status_code=422, detail="phone is required")
    if not data.specialty.strip():
        raise HTTPException(status_code=422, detail="specialty is required")
    if not data.license_number.strip():
        raise HTTPException(status_code=422, detail="license_number is required")
    if not data.clinic_address.strip():
        raise HTTPException(status_code=422, detail="clinic_address is required")
    
    if await db.user_exists(data.email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Un compte existe déjà avec cet email",
        )

    try:
        request_id = await auth_service.create_doctor_request(data.dict())

        # Notifier l'admin qu'une nouvelle demande est arrivée
        await notification_service.notify_admin_new_request(data.dict())

        logger.info("📋 Demande médecin créée : %s (id=%s)", data.email, request_id)
        return {
            "message":    "Demande créée. Vous serez notifié par email après validation.",
            "request_id": request_id,
        }
    except Exception as e:
        logger.error("❌ Error creating doctor request: %s", e)
        raise HTTPException(status_code=500, detail=f"Failed to create doctor request: {str(e)}")


@router.post("/refresh")
async def refresh_token(data: RefreshRequest):
    """
    Renouvelle l'access token via le refresh token.
    Appelé automatiquement par l'intercepteur api.ts sur erreur 401.
    Retourne : { accessToken, refreshToken, expiresIn }
    """
    tokens = await auth_service.refresh_tokens(data.refresh_token)
    if not tokens:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token invalide ou expiré",
        )
    return tokens


@router.post("/logout")
async def logout(
    data: Optional[dict] = None,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    """
    Révoque le token côté serveur.
    Appelé par : authService.ts → api.post('/api/auth/logout')
    """
    token = credentials.credentials if credentials else None
    if token:
        await auth_service.revoke_token(token)
    return {"message": "Déconnecté avec succès"}


@router.post("/forgot-password")
async def forgot_password(data: ForgotPasswordRequest):
    """
    Envoie un email de réinitialisation.
    Appelé par : authService.ts → api.post('/api/auth/forgot-password')
    Toujours retourne 200 (évite l'énumération des emails).
    """
    user = await db.get_user_by_email(data.email)
    if user:
        reset_token = await auth_service.create_reset_token(data.email)
        await notification_service.send_reset_password_email(
            email = data.email,
            name  = user.get("first_name", ""),
            token = reset_token,
        )
    logger.info("📧 Reset password demandé pour : %s", data.email)
    return {"message": "Si l'email existe, un lien de réinitialisation a été envoyé"}


@router.post("/reset-password")
async def reset_password(data: ResetPasswordRequest):
    """
    Réinitialise le mot de passe via le token reçu par email.
    Appelé par : authService.ts → api.post('/api/auth/reset-password')
    """
    success = await auth_service.reset_password(data.token, data.password)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Lien de réinitialisation invalide ou expiré",
        )
    return {"message": "Mot de passe réinitialisé avec succès"}


@router.post("/change-password")
async def change_password(
    data: ChangePasswordRequest,
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    """
    Change le mot de passe (utilisateur connecté).
    Appelé par : authService.ts → api.post('/api/auth/change-password')
    """
    if not credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    user = await auth_service.get_current_user(credentials.credentials)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)

    success = await auth_service.change_password(
        user_id      = user["id"],
        old_password = data.old_password,
        new_password = data.new_password,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ancien mot de passe incorrect",
        )
    return {"message": "Mot de passe changé avec succès"}