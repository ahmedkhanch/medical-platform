"""
backend/app.py
Point d'entrée principal FastAPI.
Regroupe et monte tous les routers définis dans backend/routes/.

Corrections appliquées depuis api_gateway/main.py :
  - datetime importé (évite NameError dans /health)
  - allow_origins depuis settings (plus de ["*"] hardcodé)
  - mcp_bus_uri depuis settings (plus de ws://localhost:8765 hardcodé)
  - Routes Flask (api_gateway/api/app.py) migrées dans leurs routers dédiés
"""

import logging
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
import os

from .config import settings
from .services.mcp_client import mcp_client
from .services.database   import db
from .routes import (
    auth_routes,
    patient_routes,
    doctor_routes,
    appointment_routes,
    emergency_routes,
    assistant_routes,
    rapport_routes,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════
# CYCLE DE VIE
# ══════════════════════════════════════════════════════════════

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Connexion MCP au démarrage — fermeture propre à l'arrêt."""
    # ✅ FIX: Initialiser les tables SQLite avant tout
    logger.info("🗄️  Initialisation de la base de données…")
    await db.init_tables()

    logger.info("🚀 Connexion au MCP bus (%s)…", settings.MCP_BUS_URI)
    await mcp_client.connect()
    logger.info("✅ MediSfax API prête")

    yield

    logger.info("👋 Fermeture de l'API…")
    await mcp_client.close()


# ══════════════════════════════════════════════════════════════
# APPLICATION
# ══════════════════════════════════════════════════════════════

app = FastAPI(
    title       = settings.APP_NAME,
    description = "API backend de la plateforme médicale MediSfax (Sfax, Tunisie)",
    version     = settings.APP_VERSION,
    lifespan    = lifespan,
    docs_url    = "/docs",
    redoc_url   = "/redoc",
)

# ── CORS ─────────────────────────────────────────────────────
# For development: allow all origins
# For production: restrict to specific domain
app.add_middleware(
    CORSMiddleware,
    allow_origins     = settings.cors_origins,  # Development: allow all | Production: restrict
    allow_credentials = True,
    allow_methods     = ["*"],  # GET, POST, PUT, DELETE, OPTIONS, etc.
    allow_headers     = ["*"],  # Content-Type, Authorization, etc.
    max_age           = 600,    # Cache preflight for 10 minutes
)

# ── Fichiers statiques (uploads) ──────────────────────────────
# ✅ FIX: Créer le dossier AVANT de le monter —
#    StaticFiles crash au démarrage si le dossier n'existe pas encore
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

# ── Fichiers statiques (overlays Grad-CAM) ────────────────────
# Mount the overlays directory so the mobile app can access overlay images
overlays_dir = os.path.join(os.path.dirname(__file__), "..", "data", "overlays")
os.makedirs(overlays_dir, exist_ok=True)
app.mount("/data/overlays", StaticFiles(directory=overlays_dir), name="overlays")

# ── Routers ──────────────────────────────────────────────────
#   Chaque fichier dans routes/ gère ses propres endpoints.
#   Le préfixe /api/<domaine> est défini ici.

app.include_router(
    auth_routes.router,
    prefix="/api/auth",
    tags=["Authentification"],
)
app.include_router(
    patient_routes.router,
    prefix="/api/patient",
    tags=["Patients"],
)
app.include_router(
    doctor_routes.router,
    prefix="/api",          # /api/directory/... et /api/doctor/... et /api/admin/...
    tags=["Médecins & Annuaire"],
)
app.include_router(
    appointment_routes.router,
    prefix="/api/appointments",
    tags=["Rendez-vous"],
)
app.include_router(
    emergency_routes.router,
    prefix="/api/health",
    tags=["Urgences & Épidémies"],
)
app.include_router(
    assistant_routes.router,
    prefix="/api/assistant",
    tags=["Assistant IA"],
)
app.include_router(
    rapport_routes.router,
    prefix="/api/rapport",
    tags=["Rapports Médicaux"],
)


# ══════════════════════════════════════════════════════════════
# ROUTES DE BASE
# ══════════════════════════════════════════════════════════════

@app.get("/", tags=["Gateway"])
async def root():
    return {
        "name":    settings.APP_NAME,
        "version": settings.APP_VERSION,
        "mcp_bus": settings.MCP_BUS_URI,
        "docs":    "/docs",
        "status":  "online",
    }


@app.get("/health", tags=["Gateway"])
async def health_check():
    return {
        "status":        "healthy",
        "mcp_connected": mcp_client.connected,
        "timestamp":     datetime.now().isoformat(),
    }


@app.post("/api/upload/image", tags=["Upload"])
async def upload_image(
    file:   UploadFile = File(...),
    folder: str        = Form("chat"),   # avatars | cabinets | chat
):
    """
    Upload d'image (avatar, cabinet, chat).
    Appelé par : uploadService.ts → uploadImage()
    """
    from .services.upload_service import handle_image_upload
    return await handle_image_upload(file, folder)


@app.post("/api/upload/document", tags=["Upload"])
async def upload_document(file: UploadFile = File(...)):
    """
    Upload de document PDF.
    Appelé par : uploadService.ts → uploadDocument()
    """
    from .services.upload_service import handle_document_upload
    return await handle_document_upload(file)