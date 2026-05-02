"""
backend/config.py
Centralise toutes les variables d'environnement.
Chargées depuis .env via python-dotenv.
"""

import os
from typing import List
from dotenv import load_dotenv

load_dotenv()


class Settings:
    # ── Application ──────────────────────────────────────────
    APP_NAME:    str  = "MediSfax API"
    APP_VERSION: str  = "1.0.0"
    DEBUG:       bool = os.getenv("DEBUG", "false").lower() == "true"

    # ── Server ───────────────────────────────────────────────
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))

    # ── CORS ─────────────────────────────────────────────────
    # dev   : CORS_ORIGINS=*
    # prod  : CORS_ORIGINS=https://app.medical-sfax.tn
    @property
    def cors_origins(self) -> List[str]:
        raw = os.getenv("CORS_ORIGINS", "*")
        return [o.strip() for o in raw.split(",")]

    # ── Database ─────────────────────────────────────────────
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./medical.db")

    # ── JWT ──────────────────────────────────────────────────
    JWT_SECRET_KEY:        str = os.getenv("JWT_SECRET_KEY", "change-me-in-production")
    JWT_ALGORITHM:         str = os.getenv("JWT_ALGORITHM", "HS256")
    JWT_ACCESS_EXPIRE_MIN: int = int(os.getenv("JWT_ACCESS_EXPIRE_MIN", "60"))
    JWT_REFRESH_EXPIRE_DAYS: int = int(os.getenv("JWT_REFRESH_EXPIRE_DAYS", "30"))

    # ── MCP Bus ──────────────────────────────────────────────
    MCP_BUS_URI: str = os.getenv("MCP_BUS_URI", "ws://localhost:8765")

    # ── Ollama / LLM ─────────────────────────────────────────
    OLLAMA_URL:      str = os.getenv("OLLAMA_URL",      "http://localhost:11434")
    OLLAMA_MODEL:    str = os.getenv("OLLAMA_MODEL",    "llama3")
    OLLAMA_MODEL_AR: str = os.getenv("OLLAMA_MODEL_AR", "qwen:7b")
    OLLAMA_MODEL_FR: str = os.getenv("OLLAMA_MODEL_FR", "mistral:7b")

    # ── SMTP (email) ─────────────────────────────────────────
    SMTP_HOST:     str = os.getenv("SMTP_HOST",     "smtp.gmail.com")
    SMTP_PORT:     int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER:     str = os.getenv("SMTP_USER",     "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SMTP_FROM:     str = os.getenv("SMTP_FROM",     "noreply@medisfax.tn")

    # ── SMS ──────────────────────────────────────────────────
    SMS_PROVIDER: str = os.getenv("SMS_PROVIDER", "none")   # twilio | orange | none
    SMS_API_KEY:  str = os.getenv("SMS_API_KEY",  "")
    SMS_SENDER:   str = os.getenv("SMS_SENDER",   "MediSfax")

    # ── Push notifications ───────────────────────────────────
    EXPO_PUSH_TOKEN_URL: str = "https://exp.host/--/api/v2/push/send"

    # ── Upload ───────────────────────────────────────────────
    UPLOAD_DIR:        str = os.getenv("UPLOAD_DIR",      "./uploads")
    MAX_UPLOAD_MB:     int = int(os.getenv("MAX_UPLOAD_MB", "10"))
    ALLOWED_MIMETYPES: List[str] = [
        "image/jpeg", "image/png", "image/webp",
        "application/pdf",
    ]

    # ── API URLs ─────────────────────────────────────────────
    BACKEND_URL: str = os.getenv("BACKEND_URL", f"http://{HOST}:{PORT}")


settings = Settings()