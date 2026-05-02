"""
backend/services/auth_service.py
Logique d'authentification : JWT, hash de mot de passe,
création de comptes, reset password.
"""

import uuid
import json
import logging
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

import bcrypt
from jose import jwt, JWTError

from .database import db
from ..config  import settings

logger = logging.getLogger(__name__)


class AuthService:

    # ══════════════════════════════════════════════════════
    # JWT
    # ══════════════════════════════════════════════════════

    def create_tokens(self, user: Dict[str, Any]) -> Dict:
        now            = datetime.utcnow()
        access_payload = {
            "sub":   str(user["id"]),
            "email": user["email"],
            "role":  user["role"],
            "iat":   now,
            "exp":   now + timedelta(minutes=settings.JWT_ACCESS_EXPIRE_MIN),
            "type":  "access",
        }
        refresh_payload = {
            "sub":  str(user["id"]),
            "iat":  now,
            "exp":  now + timedelta(days=settings.JWT_REFRESH_EXPIRE_DAYS),
            "type": "refresh",
        }

        access_token  = jwt.encode(access_payload,  settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
        refresh_token = jwt.encode(refresh_payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)

        return {
            "accessToken":  access_token,
            "refreshToken": refresh_token,
            "expiresIn":    settings.JWT_ACCESS_EXPIRE_MIN * 60,
        }

    async def get_current_user(self, token: str) -> Optional[Dict]:
        try:
            payload = jwt.decode(
                token,
                settings.JWT_SECRET_KEY,
                algorithms=[settings.JWT_ALGORITHM],
            )
            if payload.get("type") != "access":
                return None

            user_id = payload.get("sub")
            if not user_id:
                return None

            if await db.is_token_revoked(token):
                return None

            return await db.get_user_by_id(user_id)

        except JWTError as e:
            logger.debug("JWT invalide : %s", e)
            return None

    async def refresh_tokens(self, refresh_token: str) -> Optional[Dict]:
        try:
            payload = jwt.decode(
                refresh_token,
                settings.JWT_SECRET_KEY,
                algorithms=[settings.JWT_ALGORITHM],
            )
            if payload.get("type") != "refresh":
                return None

            user = await db.get_user_by_id(payload["sub"])
            if not user:
                return None

            return self.create_tokens(user)

        except JWTError:
            return None

    async def revoke_token(self, token: str) -> None:
        await db.revoke_token(token)

    # ══════════════════════════════════════════════════════
    # AUTHENTIFICATION
    # ══════════════════════════════════════════════════════

    async def authenticate(self, email: str, password: str,
                           role: Optional[str] = None) -> Optional[Dict]:
        user = await db.get_user_by_email(email)
        if not user:
            return None

        if not self._verify_password(password, user["password_hash"]):
            return None

        if role and user.get("role") != role:
            logger.warning("Tentative login avec mauvais rôle : %s (attendu %s)", user["role"], role)
            return None

        if user.get("role") == "doctor" and user.get("status") == "pending":
            logger.warning("Médecin non approuvé tente de se connecter : %s", email)
            return None

        return {k: v for k, v in user.items() if k != "password_hash"}

    # ══════════════════════════════════════════════════════
    # CRÉATION DE COMPTES
    # ══════════════════════════════════════════════════════

    async def create_patient(self, data: Dict) -> Dict:
        """Crée un compte patient actif + profil MCP."""
        user = {
            "id":            str(uuid.uuid4()),
            "email":         data["email"],
            "password_hash": self._hash_password(data["password"]),
            "role":          "patient",
            "status":        "active",
            "first_name":    data["first_name"],
            "last_name":     data["last_name"],
            "phone":         data["phone"],
            "birth_date":    data["birth_date"],
            "gender":        data["gender"],
            "address":       data.get("address"),
            "national_id":   data.get("national_id"),
            "created_at":    datetime.utcnow().isoformat(),
        }
        await db.save_user(user)

        # Créer le profil patient dans l'agent MCP
        from .mcp_client import mcp_client
        try:
            await mcp_client.request(
                capability="patient.create",
                data={
                    "user_id":    user["id"],
                    "first_name": user["first_name"],
                    "last_name":  user["last_name"],
                    "email":      user["email"],
                    "phone":      user["phone"],
                    "birth_date": user["birth_date"],
                    "gender":     user["gender"],
                },
            )
        except Exception as e:
            logger.error("❌ patient.create MCP après register : %s", e)

        return {k: v for k, v in user.items() if k != "password_hash"}

    async def create_doctor_request(self, data: Dict) -> str:
        """
        Crée une DoctorRequest (status=pending).
        Les champs supplémentaires (fee, district, etc.) sont stockés
        en JSON dans la colonne extra_data.
        """
        password_hash = self._hash_password(data["password"])
        request_id    = str(uuid.uuid4())

        request = {
            "id":             request_id,
            "status":         "pending",
            "created_at":     datetime.utcnow().isoformat(),

            "first_name":     data["first_name"],
            "last_name":      data["last_name"],
            "email":          data["email"],
            "password_hash":  password_hash,
            "phone":          data["phone"],
            "specialty":      data["specialty"],
            "license_number": data["license_number"],
            "clinic_address": data["clinic_address"],
            "description":    data.get("description", ""),

            "extra_data": json.dumps({
                "consultation_fee": data.get("consultation_fee"),
                "district":         data.get("district"),
                "languages":        data.get("languages", []),
                "accepts_distance": data.get("accepts_distance", False),
                "years_experience": data.get("years_experience"),
                "cabinet_images":   data.get("cabinet_images", []),
                "avatar":           data.get("avatar"),

                # ✅ NEW FIELDS (FIX YOUR ISSUE)
                "working_hours":    data.get("working_hours", []),
                "facility":         data.get("facility"),
                "is_available":     data.get("is_available", True)
            }),
        }

        await db.save_doctor_request(request)
        logger.info("📋 DoctorRequest créée : %s", request_id)
        return request_id

    async def approve_doctor(self, request_id: str) -> Optional[Dict]:
        """
        Approuve une demande médecin → crée le compte actif.
        Les champs extra sont lus depuis extra_data JSON.
        """
        request = await db.get_doctor_request(request_id)
        if not request:
            return None

        extra = {}
        if request.get("extra_data"):
            try:
                extra = json.loads(request["extra_data"])
            except Exception:
                pass

        user = {
            "id":               str(uuid.uuid4()),
            "email":            request["email"],
            "password_hash":    request["password_hash"],
            "role":             "doctor",
            "status":           "active",

            "first_name":       request["first_name"],
            "last_name":        request["last_name"],
            "phone":            request["phone"],
            "specialty":        request["specialty"],
            "license_number":   request.get("license_number"),
            "clinic_address":   request.get("clinic_address"),
            "description":      request.get("description", ""),

            # existing extra
            "consultation_fee": extra.get("consultation_fee"),
            "district":         extra.get("district"),
            "languages":        extra.get("languages", []),
            "accepts_distance": extra.get("accepts_distance", False),
            "years_experience": extra.get("years_experience"),
            "cabinet_images":   extra.get("cabinet_images", []),
            "avatar":           extra.get("avatar"),

            # ✅ NEW FIELDS
            "working_hours":    extra.get("working_hours", []),
            "facility":         extra.get("facility"),
            "is_available":     extra.get("is_available", True),

            "created_at":       datetime.utcnow().isoformat(),
        }

        await db.save_user(user)
        await db.update_doctor_request(request_id, {
            "status":  "approved",
            "user_id": user["id"],
        })

        logger.info("✅ Médecin approuvé : %s", user["email"])
        return {k: v for k, v in user.items() if k != "password_hash"}

    # ══════════════════════════════════════════════════════
    # RESET PASSWORD
    # ══════════════════════════════════════════════════════

    async def create_reset_token(self, email: str) -> str:
        token = str(uuid.uuid4())
        await db.save_reset_token(email, token, expires_in_minutes=60)
        return token

    async def reset_password(self, token: str, new_password: str) -> bool:
        email = await db.get_email_by_reset_token(token)
        if not email:
            return False
        await db.update_user_password(email, self._hash_password(new_password))
        await db.delete_reset_token(token)
        return True

    async def change_password(self, user_id: str, old_password: str,
                              new_password: str) -> bool:
        user = await db.get_user_by_id(user_id)
        if not user or not self._verify_password(old_password, user["password_hash"]):
            return False
        await db.update_user_password(user["email"], self._hash_password(new_password))
        return True

    # ══════════════════════════════════════════════════════
    # HELPERS
    # ══════════════════════════════════════════════════════

    @staticmethod
    def _hash_password(password: str) -> str:
        return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

    @staticmethod
    def _verify_password(password: str, hash_: str) -> bool:
        try:
            return bcrypt.checkpw(password.encode(), hash_.encode())
        except Exception:
            return False


auth_service = AuthService()