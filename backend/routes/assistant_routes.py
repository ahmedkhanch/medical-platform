"""
backend/routes/assistant_routes.py
Routes chatbot IA médical : chat, traduction, WebSocket, voix, RAG, protocoles.
"""

import json
import logging
from datetime import datetime
from typing import Dict, Any, Optional

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel

from ..services.mcp_client       import mcp_client
from ..services.language_router  import (
    LanguageRouter, LLMRouter, ToolSelector,
    Language, Intent,
)
from ..services.auth_service     import auth_service

logger = logging.getLogger(__name__)
router = APIRouter()
bearer = HTTPBearer(auto_error=False)

language_router = LanguageRouter()
llm_router      = LLMRouter()
tool_selector   = ToolSelector(llm_router)


# ── JWT optionnel ─────────────────────────────────────────────
async def get_optional_user(
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    if not credentials:
        return None
    return await auth_service.get_current_user(credentials.credentials)


# ══════════════════════════════════════════════════════════════
# SCHÉMAS PYDANTIC
# ══════════════════════════════════════════════════════════════

class ChatRequest(BaseModel):
    message:     str
    user_id:     Optional[str]            = "anonymous"
    context:     Optional[Dict[str, Any]] = {}
    language:    Optional[str]            = "fr"  # en, fr, ar, tn
    attachments: Optional[list]           = None  # [{"url": "/uploads/...", "name": "...", "type": "image/jpeg"}]


class TranslateRequest(BaseModel):
    text:            str
    target_language: Optional[str] = "french"


# ══════════════════════════════════════════════════════════════
# HELPERS — PROMPTS (fallback only)
# ══════════════════════════════════════════════════════════════

def _build_medical_prompt(message: str, language: Language, user_context: Dict) -> str:
    age       = user_context.get("age",       "inconnu / غير معروف")
    allergies = user_context.get("allergies", "aucune / لا يوجد")
    if language == Language.TUNISIAN:
        return (
            f"أنت مساعد طبي بصفاقس. جاوب بلغة دارجة تونسية.\n\n"
            f"معلومات المريض — العمر: {age} — الحساسية: {allergies}\n\n"
            f"السؤال: {message}\n\n"
            "قواعد: لا تشخيص طبي — إذا خطير انصح بـ 190 — لغة بسيطة — كن متعاطف"
        )
    if language == Language.ARABIC:
        return (
            f"أنت مساعد طبي بصفاقس. أجب باللغة العربية.\n\n"
            f"معلومات المريض — العمر: {age} — الحساسية: {allergies}\n\n"
            f"السؤال: {message}\n\n"
            "قواعد: لا تشخيص طبي — إذا خطير انصح بـ 190 — لغة بسيطة"
        )
    return (
        f"Tu es un assistant médical pour Sfax. Réponds en français.\n\n"
        f"Patient — Âge : {age} — Allergies : {allergies}\n\n"
        f"Question : {message}\n\n"
        "Règles : pas de diagnostic médical — si grave, conseille le 190 — langage simple"
    )


def _build_general_prompt(message: str, language: Language) -> str:
    if language == Language.TUNISIAN:
        return (
            f"أنت مساعد طبي بصفاقس. جاوب بلغة دارجة تونسية.\n"
            f"السؤال: {message}\n"
            "قواعد: معلومات مفيدة — ما تعطيش تشخيص — إذا خطير انصح بـ 190"
        )
    if language == Language.ARABIC:
        return (
            f"أنت مساعد طبي بصفاقس. أجب باللغة العربية.\n"
            f"السؤال: {message}\n"
            "قواعد: معلومات مفيدة — لا تشخيص طبي"
        )
    return (
        f"Tu es un assistant médical pour Sfax. Réponds en français.\n"
        f"Question : {message}\n"
        "Règles : informations utiles — pas de diagnostic médical"
    )


# ══════════════════════════════════════════════════════════════
# IMAGE ANALYSIS DETECTION (Approach A: Smart Chat)
# ══════════════════════════════════════════════════════════════

def _should_analyze_image(message: str, attachments: Optional[list]) -> bool:
    """
    Detect if user wants to analyze an image.
    Checks: message contains image analysis keywords + has image attachment
    
    Keywords: analyze, report, results, scan, mri, irm, interpret, detect, find
    """
    if not attachments:
        return False
    
    # Check if attachments contain images
    has_image = any(att.get("type", "").startswith("image/") for att in attachments)
    if not has_image:
        return False
    
    # Check message for analysis keywords
    analysis_keywords = [
        "analyze", "analysis",
        "report", "results",
        "scan", "scanning",
        "mri", "irm", "image",
        "interpret", "interpretation",
        "detect", "detection",
        "see", "show", "show me"
    ]
    
    message_lower = message.lower()
    return any(keyword in message_lower for keyword in analysis_keywords)


async def handle_image_analysis(
    image_url: str,
    language: str,
    user_id: str,
    message: str
) -> Dict:
    """
    Route image analysis request to imageAnalysisAgent via MCP bus.
    """
    logger.info("📸 Detected image analysis request — routing to imageAnalysisAgent")
    
    try:
        result = await mcp_client.request(
            capability="image.analyze",
            data={
                "image_path": image_url,  # Will be resolved in agent (/uploads/... → absolute path)
                "language": language,
                "user_id": user_id,
            },
            timeout=300,  # 5 minutes for CNN + LLM
        )
        logger.info("✅ Image analysis completed (%.1fs)", result.get("processing_time_seconds", 0))
        return result
    except Exception as e:
        logger.error("❌ Image analysis failed: %s", e)
        raise HTTPException(
            status_code=500,
            detail=f"Image analysis failed: {str(e)}"
        )


# ══════════════════════════════════════════════════════════════
# HANDLERS INTERNES (fallback)
# ══════════════════════════════════════════════════════════════

async def handle_emergency(message: str, language: Language,
                            user_id: str, user_context: Dict) -> Dict:
    try:
        mcp_result = await mcp_client.request(
            capability="emergency.trigger",
            data={
                "user_id":   user_id,
                "message":   message,
                "location":  user_context.get("location"),
                "timestamp": datetime.now().isoformat(),
            },
            timeout=10,
        )
    except Exception as e:
        logger.error("❌ emergency.trigger : %s", e)
        mcp_result = {"alert_id": "unknown"}

    responses = {
        Language.TUNISIAN: "🚨 هذا وضع طارئ! اتصل بـ 190 فيسع.",
        Language.ARABIC:   "🚨 هذه حالة طارئة! اتصل بـ 190 فورًا.",
        Language.FRENCH:   "🚨 URGENCE ! Appelez le 190 immédiatement.",
        Language.MIXED:    "🚨 URGENCE ! Appelez le 190 immédiatement.",
        Language.UNKNOWN:  "🚨 URGENCE ! Appelez le 190 immédiatement.",
    }
    return {
        "success":           True,
        "response":          responses.get(language, responses[Language.FRENCH]),
        "language":          language.value,
        "emergency":         True,
        "alert_id":          mcp_result.get("alert_id"),
        "emergency_numbers": ["190"],
        "actions": [{"type": "call", "label": "Appeler le SAMU (190)", "number": "190"}],
    }


async def handle_with_mcp(message: str, language: Language, intent: Intent,
                           user_id: str, user_context: Dict) -> Dict:
    tool_name, tool_params = await tool_selector.select_tool(message, language, user_context)
    logger.info("🔧 Intent: %s → Tool: %s", intent, tool_name)

    if not tool_name:
        tool_name = {
            Intent.APPOINTMENT:   "appointment.create",
            Intent.DOCTOR_SEARCH: "doctor.search",
            Intent.PHARMACY:      "pharmacy.find",
            Intent.PATIENT_INFO:  "patient.info",
            Intent.MEDICATION:    "medication.advice",
        }.get(intent)
        tool_params = {}

    if not tool_name:
        return await handle_general_question(message, language, user_id)

    tool_params["user_id"] = user_id
    tool_params["message"] = message

    try:
        mcp_result    = await mcp_client.request(capability=tool_name, data=tool_params, timeout=30)
        prompt        = (
            f'Message : "{message}"\nAction : {tool_name}\n'
            f"Résultat : {json.dumps(mcp_result, ensure_ascii=False)}\n\n"
            f"Génère une réponse naturelle en {language.value}."
        )
        response_text = await llm_router.query_llm(prompt, language)
        return {
            "success":       True,
            "response":      response_text,
            "language":      language.value,
            "action":        tool_name,
            "action_result": mcp_result,
            "mode":          "mcp_with_llm",
        }
    except Exception as e:
        logger.error("❌ MCP %s : %s", tool_name, e)
        return await handle_general_question(message, language, user_id)


async def handle_medical_question(message: str, language: Language,
                                   user_id: str, user_context: Dict) -> Dict:
    prompt   = _build_medical_prompt(message, language, user_context)
    response = await llm_router.query_llm(prompt, language)
    return {"success": True, "response": response, "language": language.value, "mode": "medical_llm"}


async def handle_general_question(message: str, language: Language, user_id: str) -> Dict:
    prompt   = _build_general_prompt(message, language)
    response = await llm_router.query_llm(prompt, language)
    return {"success": True, "response": response, "language": language.value, "mode": "general_llm"}


# ══════════════════════════════════════════════════════════════
# ROUTES REST
# ══════════════════════════════════════════════════════════════

@router.post("/message")
async def chat_endpoint(
    request: ChatRequest,
    user = Depends(get_optional_user),
):
    """
    Point d'entrée principal du chatbot.
    Routes through bus → main_assistant (RAG + SymptomChecker + memory).
    Falls back to direct LLM if agent unavailable.
    
    NEW: Smart image detection — if message + image attachment with analysis keywords,
    automatically routes to imageAnalysisAgent instead of chat.
    
    Appelé par : chatService.ts → sendMessage()
    """
    message      = request.message.strip()
    user_id      = request.user_id or (str(user["id"]) if user else "anonymous")
    user_context = request.context or {}
    language     = request.language or "fr"
    attachments  = request.attachments or []

    if not message:
        return {"response": "Veuillez écrire un message.", "language": "french"}

    logger.info("📨 [%s] %s…", user_id, message[:80])

    # ── CHECK #1: Image Analysis (Approach A - Smart Chat) ────
    # If user sends image + "analyze/report/scan" keywords → image analysis
    if _should_analyze_image(message, attachments):
        logger.info("🖼️  Detected image analysis request (message + image attachment)")
        try:
            # Extract image URL from first attachment
            image_url = attachments[0].get("url")
            return await handle_image_analysis(image_url, language, user_id, message)
        except Exception as e:
            logger.error("❌ Image analysis routing failed: %s", e)
            # Fall through to normal chat if image analysis fails

    # ── PRIMARY: route through bus to main_assistant ──────────
    try:
        # ✅ OPTIMIZATION: Reduced timeout for faster failure
        # Medical context: respond quickly or fail gracefully
        # With RAG disabled, should complete in 15-30 seconds
        result = await mcp_client.request(
            capability="assistant.chat",
            data={
                "message": message,
                "user_id": user_id,
                "context": user_context,
            },
            timeout=45,  # ⬇️ 120s → 45s (still provides margin but prevents 3-min hangs)
        )
        logger.info("✅ assistant.chat responded (mode: %s)", result.get("mode", "rag"))
        return result

    except Exception as e:
        logger.warning("⚠️ assistant.chat unavailable (%s) — falling back to direct LLM", e)

    # ── FALLBACK: direct LLM if bus/agent unavailable ─────────
    try:
        language, _        = await language_router.detect_language(message)
        is_urgent, conf    = await language_router.is_emergency(message, language)

        if is_urgent or conf > 0.8:
            logger.warning("🚨 Urgence [%s]", user_id)
            return await handle_emergency(message, language, user_id, user_context)

        intent, intent_conf = await language_router.detect_intent(message, language)
        logger.info("🎯 Fallback intent: %s (%.2f)", intent, intent_conf)

        # ✅ OPTIMIZATION: Lower threshold for practical intents
        # appointment/doctor/pharmacy keywords are strong signals even at 0.5+ confidence
        practical = {Intent.APPOINTMENT, Intent.DOCTOR_SEARCH, Intent.PHARMACY,
                     Intent.PATIENT_INFO, Intent.MEDICATION}
        if intent in practical and intent_conf > 0.5:  # ⬇️ 0.7 → 0.5 (more responsive)
            return await handle_with_mcp(message, language, intent, user_id, user_context)

        if intent in {Intent.MEDICAL_QUESTION, Intent.SYMPTOM}:
            return await handle_medical_question(message, language, user_id, user_context)

        return await handle_general_question(message, language, user_id)

    except Exception as fallback_error:
        logger.error("❌ Fallback also failed: %s", fallback_error)
        raise HTTPException(status_code=500, detail="Service temporairement indisponible")


@router.get("/conversation/{user_id}")
async def get_conversation_history(user_id: str, _user=Depends(get_optional_user)):
    """Historique de conversation d'un utilisateur."""
    try:
        result = await mcp_client.request(
            capability="assistant.get_conversation",
            data={"user_id": user_id},
        )
        return result
    except Exception as e:
        logger.error("❌ assistant.get_conversation : %s", e)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/suggestions")
async def get_suggestions():
    return {
        "suggestions": [
            "Je cherche un cardiologue à Sfax",
            "J'ai de la fièvre depuis 3 jours",
            "Pharmacies de garde ce soir",
            "Comment gérer mon diabète ?",
        ]
    }


@router.post("/translate")
async def translate_text(request: TranslateRequest):
    lang_map = {
        "french":   Language.FRENCH,
        "arabic":   Language.ARABIC,
        "tunisian": Language.TUNISIAN,
    }
    target     = lang_map.get(request.target_language, Language.FRENCH)
    prompt     = f"Traduis ce texte en {request.target_language} (naturel) : {request.text}"
    translated = await llm_router.query_llm(prompt, target)
    return {"original": request.text, "translated": translated, "target": request.target_language}


@router.get("/languages")
async def get_supported_languages():
    return {
        "languages": [
            {"code": "fr", "name": "Français",      "flag": "🇫🇷"},
            {"code": "ar", "name": "العربية",         "flag": "🇸🇦"},
            {"code": "tn", "name": "تونسي / Derja",  "flag": "🇹🇳"},
        ]
    }


# ── Voix ─────────────────────────────────────────────────────

@router.post("/voice/recognize")
async def voice_recognize(data: dict):
    audio_b64 = data.get("audio")
    language  = data.get("language", "fr-FR")
    if not audio_b64:
        raise HTTPException(status_code=400, detail="Audio requis")
    try:
        return await mcp_client.request(
            capability="voice.recognize",
            data={"audio": audio_b64, "language": language},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/voice/synthesize")
async def voice_synthesize(data: dict):
    text     = (data.get("text") or "").strip()
    language = data.get("language", "french")
    if not text:
        raise HTTPException(status_code=400, detail="Texte requis")
    try:
        return await mcp_client.request(
            capability="voice.synthesize",
            data={"text": text, "language": language},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── RAG ──────────────────────────────────────────────────────

@router.post("/rag/query")
async def rag_query(data: dict):
    question = (data.get("question") or "").strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question requise")
    try:
        return await mcp_client.request(
            capability="rag.query",
            data={"question": question, "user_id": "anonymous"},
            timeout=120,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ── Image Analysis (IRM/Medical Images) ──────────────────────

@router.post("/analyze-image")
async def analyze_image(
    request: dict,
    user = Depends(get_optional_user),
):
    """
    Analyze medical IRM image and generate report.
    No patient info required — completely anonymous.
    Routes to dedicated imageAnalysisAgent via MCP bus.
    
    Request body:
    {
      "image_path": "/path/to/image.jpg",     # OR
      "image_base64": "iVBORw0KGgo...",        # Base64 encoded image
      "language": "fr"                          # Optional: en, fr, ar, tn (default: fr)
    }
    """
    image_path = request.get("image_path")
    image_base64 = request.get("image_base64")
    language = request.get("language", "fr")
    user_id = str(user["id"]) if user else "anonymous"
    
    if not image_path and not image_base64:
        raise HTTPException(
            status_code=400,
            detail="Image required: provide either 'image_path' or 'image_base64'"
        )
    
    logger.info("📸 [%s] Image analysis request (language: %s)", user_id, language)
    
    try:
        # Route to dedicated imageAnalysisAgent via MCP bus
        result = await mcp_client.request(
            capability="image.analyze",
            data={
                "image_path": image_path,
                "image_base64": image_base64,
                "language": language,
                "user_id": user_id,
            },
            timeout=300,  # 5 minutes for CNN + LLM processing
        )
        
        logger.info("✅ Image analysis completed (%.1fs)", result.get("processing_time_seconds", 0))
        return result
        
    except Exception as e:
        logger.error("❌ Image analysis failed: %s", e)
        raise HTTPException(
            status_code=500,
            detail=f"Image analysis failed: {str(e)}"
        )


# ── Protocoles ───────────────────────────────────────────────

@router.get("/protocols/{protocol_name}")
async def get_protocol(protocol_name: str):
    try:
        result = await mcp_client.request(
            capability="protocols.get",
            data={"protocol_name": protocol_name},
        )
        return {"success": result is not None, "protocol": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/protocols/search")
async def search_protocols(q: str = ""):
    try:
        return await mcp_client.request(
            capability="protocols.search",
            data={"keyword": q},
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/emergency/protocols")
async def get_emergency_protocols():
    try:
        return await mcp_client.request(capability="protocols.emergency", data={})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ══════════════════════════════════════════════════════════════
# WEBSOCKET
# ══════════════════════════════════════════════════════════════

@router.websocket("/ws/chat")
async def websocket_chat(websocket: WebSocket):
    """WebSocket temps réel pour le chat."""
    await websocket.accept()
    user_id = f"ws_{id(websocket)}"
    logger.info("🔌 WebSocket connecté : %s", user_id)

    try:
        while True:
            data         = await websocket.receive_json()
            message      = (data.get("message") or "").strip()
            user_context = data.get("context", {})

            if not message:
                await websocket.send_json({"response": "Veuillez écrire un message.", "language": "french"})
                continue

            result = await chat_endpoint(ChatRequest(
                message=message, user_id=user_id, context=user_context,
            ))
            await websocket.send_json(result)

    except WebSocketDisconnect:
        logger.info("🔌 WebSocket déconnecté : %s", user_id)
    except Exception as e:
        logger.error("❌ Erreur WebSocket %s : %s", user_id, e)
        try:
            await websocket.send_json({"error": "Erreur serveur", "success": False})
        except Exception:
            pass