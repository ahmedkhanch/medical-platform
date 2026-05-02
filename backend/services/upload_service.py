"""
backend/services/upload_service.py
Gestion des uploads fichiers (images, PDF).
Appelé par les routes /api/upload/* dans app.py.
"""

import os
import uuid
import logging
import aiofiles
from typing import Optional
from fastapi import UploadFile, HTTPException

from ..config import settings

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_DOC_TYPES   = {"application/pdf"}


class UploadService:

    async def save_image(self, file: UploadFile,
                          folder: str = "chat") -> str:
        """
        Sauvegarde une image et retourne son URL publique.
        folder: avatars | cabinets | chat
        """
        await self._validate_file(file, ALLOWED_IMAGE_TYPES)

        ext       = file.filename.rsplit(".", 1)[-1].lower() if file.filename else "jpg"
        filename  = f"{uuid.uuid4().hex}.{ext}"
        dest_dir  = os.path.join(settings.UPLOAD_DIR, folder)
        os.makedirs(dest_dir, exist_ok=True)
        dest_path = os.path.join(dest_dir, filename)

        async with aiofiles.open(dest_path, "wb") as f:
            content = await file.read()
            await f.write(content)

        logger.info("🖼 Image sauvegardée : %s/%s", folder, filename)
        return f"/uploads/{folder}/{filename}"

    async def save_document(self, file: UploadFile) -> str:
        """Sauvegarde un PDF et retourne son URL publique."""
        await self._validate_file(file, ALLOWED_DOC_TYPES)

        filename  = f"{uuid.uuid4().hex}.pdf"
        dest_dir  = os.path.join(settings.UPLOAD_DIR, "documents")
        os.makedirs(dest_dir, exist_ok=True)
        dest_path = os.path.join(dest_dir, filename)

        async with aiofiles.open(dest_path, "wb") as f:
            content = await file.read()
            await f.write(content)

        logger.info("📄 Document sauvegardé : %s", filename)
        return f"/uploads/documents/{filename}"

    async def _validate_file(self, file: UploadFile, allowed: set) -> None:
        """Vérifie le type MIME et la taille du fichier."""
        if file.content_type not in allowed:
            raise HTTPException(
                status_code=422,
                detail=f"Type de fichier non autorisé : {file.content_type}. "
                       f"Autorisés : {', '.join(allowed)}",
            )

        # Lire et remettre le curseur à 0 pour vérifier la taille
        content = await file.read()
        await file.seek(0)
        size_mb = len(content) / (1024 * 1024)

        if size_mb > settings.MAX_UPLOAD_MB:
            raise HTTPException(
                status_code=413,
                detail=f"Fichier trop volumineux : {size_mb:.1f} MB (max {settings.MAX_UPLOAD_MB} MB)",
            )


upload_service = UploadService()


# ── Handler utilisé dans app.py ───────────────────────────────
async def handle_image_upload(
    file:   UploadFile,
    folder: str = "chat",
) -> dict:
    url = await upload_service.save_image(file, folder)
    return {"url": url, "filename": os.path.basename(url)}


async def handle_document_upload(file: UploadFile) -> dict:
    url = await upload_service.save_document(file)
    return {"url": url, "filename": os.path.basename(url)}