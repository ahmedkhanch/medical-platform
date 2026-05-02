"""
assistant_ia/main_assistant.py
Agent IA principal — connecté au bus MCP via WebSocket.
"""

import asyncio
import json
import logging
import os
import sys
from datetime import datetime          # ✅ only this one
from pathlib import Path
from typing import Dict, Optional

import websockets

sys.path.insert(0, str(Path(__file__).parent.parent))

from assistant_ia.rag.medical_rag import MedicalRAG
from assistant_ia.specialized_assistants.symptom_checker import SymptomChecker
from backend.services.language_router import LanguageRouter, LLMRouter, Intent, Language

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("main_assistant")

BUS_URL    = os.getenv("MCP_BUS_URL",  "ws://localhost:8765")
SERVICE_ID = "main_assistant"
MEMORY_DIR = "./data/memory"

CAPABILITIES = [
    "assistant.chat",
    "rag.query",
    "symptom.analyze",
    "assistant.get_conversation",
]

EMERGENCY_RESPONSE = {
    "en": """🚨 MEDICAL EMERGENCY DETECTED

EMERGENCY NUMBERS FOR SFAX:
- SAMU (Ambulance): 190
- Fire Department: 198
- Police: 197

WHAT TO DO:
1. Call 190 immediately
2. Clearly describe the symptoms
3. Don't stay alone
4. Follow the operator's instructions

⚠️ This message is automatic. Call 190 now.""",

    "fr": """🚨 URGENCE MÉDICALE DÉTECTÉE

NUMÉROS D'URGENCE SFAX :
- SAMU : 190
- Pompiers : 198
- Police : 197

CONDUITE À TENIR :
1. Appelez immédiatement le 190
2. Décrivez clairement les symptômes
3. Ne restez pas seul(e)
4. Suivez les instructions de l'opérateur

⚠️ Ce message est automatique. Composez le 190 maintenant.""",

    "ar": """🚨 حالة طارئة طبية

أرقام الطوارئ :
- SAMU : 190
- الإطفاء : 198
- الشرطة : 197

اتصل بـ 190 فوراً""",

    "tn": """🚨 طارئ طبي

أرقام الطوارئ :
- SAMU : 190
- الحماية المدنية : 198

اتصل بـ 190 توا باش"""
}


# ══════════════════════════════════════════════════════════════
# MEMORY MANAGER
# ══════════════════════════════════════════════════════════════

class MemoryManager:
    def __init__(self, memory_dir: str = MEMORY_DIR):
        self.memory_dir = memory_dir
        os.makedirs(memory_dir, exist_ok=True)

    def _path(self, user_id: str) -> str:
        safe_id = "".join(c for c in user_id if c.isalnum() or c in "-_")
        return os.path.join(self.memory_dir, f"{safe_id}.json")

    def load(self, user_id: str) -> str:
        try:
            path = self._path(user_id)
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f).get("summary", "")
        except Exception as e:
            logger.warning("⚠️ Memory load failed for %s: %s", user_id, e)
        return ""

    def save(self, user_id: str, summary: str) -> None:
        try:
            with open(self._path(user_id), "w", encoding="utf-8") as f:
                json.dump({"summary": summary}, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning("⚠️ Memory save failed for %s: %s", user_id, e)

    def clear(self, user_id: str) -> None:
        path = self._path(user_id)
        if os.path.exists(path):
            os.remove(path)
            logger.info("🗑️ Memory cleared for %s", user_id)


# ══════════════════════════════════════════════════════════════
# ASSISTANT AGENT
# ══════════════════════════════════════════════════════════════

class AssistantAgent:
    def __init__(self):
        self.memory     = MemoryManager()
        self.rag        = None
        self.llm_router = LLMRouter()
        self._ready     = False

    def setup(self) -> bool:
        logger.info("⏳ Chargement ChromaDB...")
        self.rag = MedicalRAG(
            persist_directory="./data/models/chroma_db",
            embedding_model="nomic-embed-text",
            collection_name="documents",
        )
        if not self.rag.load_vectorstore():
            logger.error("❌ ChromaDB introuvable")
            return False
        self.rag.setup_qa_chain(llm_model="mistral:7b-instruct")
        self._ready = True
        logger.info("✅ AssistantAgent prêt")
        return True

    # ── Main router ───────────────────────────────────────────

    async def handle(self, capability: str, data: Dict) -> Dict:
        if capability == "assistant.chat":
            return await self._handle_chat(data)
        if capability == "rag.query":
            return await self._handle_rag(data)
        if capability == "symptom.analyze":
            return await self._handle_symptom(data)
        if capability == "assistant.get_conversation":
            return await self._handle_get_conversation(data)
        return {"success": False, "error": f"Capability inconnue: {capability}"}

    # ── Chat ──────────────────────────────────────────────────

    async def _handle_chat(self, data: Dict) -> Dict:
        message = data.get("message", "").strip()
        user_id = data.get("user_id", "anonymous")
        start_time = datetime.now()

        if not message:
            return {"success": False, "error": "Message vide"}

        # 🚀 OPTIMIZATION: Run language detection + symptom analysis in PARALLEL
        # These two are independent and don't depend on each other
        logger.info("🔄 Starting parallel pre-processing (lang detection + symptom analysis)…")
        language_task = asyncio.create_task(LanguageRouter.detect_language(message))
        symptom_task = asyncio.create_task(asyncio.to_thread(SymptomChecker.analyze, message))
        
        language, lang_conf = await language_task
        symptom_result = await symptom_task
        logger.info("🌍 Langue: %s (%.2f) | 📊 Symptoms analyzed — %.1fs", language.value, lang_conf, (datetime.now() - start_time).total_seconds())

        # Check for emergency (depends on language from previous step)
        is_urgent, urg_conf = await LanguageRouter.is_emergency(message, language)
        if is_urgent:
            logger.info("🚨 Urgence détectée (%.2f) — %.1fs", urg_conf, (datetime.now() - start_time).total_seconds())
            lang_key = {
                Language.ENGLISH: "en", Language.FRENCH: "fr", Language.ARABIC: "ar", Language.TUNISIAN: "tn"
            }.get(language, "en")
            return {
                "success":   True,
                "response":  EMERGENCY_RESPONSE.get(lang_key, EMERGENCY_RESPONSE["en"]),
                "intent":    "emergency",
                "language":  language.value,
                "emergency": True,
            }

        # Intent detection (depends on language)
        intent, intent_conf = await LanguageRouter.detect_intent(message, language)
        logger.info("🎯 Intent: %s (%.2f) — %.1fs", intent.value, intent_conf, (datetime.now() - start_time).total_seconds())

        summary = self.memory.load(user_id)

        # ✅ OPTIMIZATION: For high-confidence practical intents, route directly to agents
        # Skip the slow LLM for appointment/doctor/pharmacy queries
        practical_intents = {Intent.APPOINTMENT, Intent.DOCTOR_SEARCH, Intent.PHARMACY, Intent.PATIENT_INFO}
        if intent in practical_intents and intent_conf > 0.6:
            logger.info("⏳ Routing to MCP agent directly (high-confidence intent) — %.1fs", (datetime.now() - start_time).total_seconds())
            
            # ✅ Smart routing based on message context
            tool_name = self._determine_capability(message, intent)
            
            if tool_name:
                try:
                    # Try MCP agent first
                    from backend.services.mcp_client import mcp_client
                    mcp_result = await mcp_client.request(
                        capability=tool_name,
                        data={"message": message, "user_id": user_id},
                        timeout=20
                    )
                    logger.info("✅ MCP result received (capability=%s) — %.1fs", tool_name, (datetime.now() - start_time).total_seconds())
                    
                    # ✅ For retrieval operations, return results directly (no LLM)
                    if self._is_retrieval_operation(tool_name):
                        logger.info("📋 Retrieval operation — returning results directly (no LLM formatting)")
                        
                        # Format as readable output
                        if isinstance(mcp_result, dict) and "appointments" in mcp_result:
                            # Appointment list formatting
                            apts = mcp_result.get("appointments", [])
                            if not apts:
                                response = "You have no appointments scheduled."
                            else:
                                response = f"You have {len(apts)} appointment(s):\n\n"
                                for apt in apts:
                                    doctor = apt.get('doctor_name', 'Unknown Doctor')
                                    date = apt.get('date', 'Unknown Date')
                                    time = apt.get('time', 'Unknown Time')
                                    status = apt.get('status', 'pending')
                                    response += f"• {doctor} on {date} at {time} ({status})\n"
                        elif isinstance(mcp_result, dict) and "slots" in mcp_result:
                            # Available slots formatting
                            slots = mcp_result.get("slots", [])
                            if not slots:
                                response = "No available slots for that date."
                            else:
                                response = f"Available times: {', '.join(slots)}"
                        elif isinstance(mcp_result, dict) and "results" in mcp_result:
                            # Search results formatting
                            results = mcp_result.get("results", [])
                            count = len(results)
                            if count == 0:
                                response = "No results found."
                            else:
                                response = f"Found {count} result(s):\n\n"
                                for i, result in enumerate(results[:5], 1):  # Limit to 5
                                    if isinstance(result, dict):
                                        name = result.get('name', 'Unknown')
                                        specialty = result.get('specialty', '')
                                        response += f"{i}. {name}"
                                        if specialty:
                                            response += f" ({specialty})"
                                        response += "\n"
                                if count > 5:
                                    response += f"\n...and {count - 5} more"
                        else:
                            # Default: return as JSON
                            response = json.dumps(mcp_result, ensure_ascii=False, indent=2)
                    else:
                        # ✅ For action operations (create, update, delete), use LLM formatting
                        logger.info("✨ Action operation — formatting with LLM for natural response")
                        try:
                            prompt = f'User asked: "{message}"\nResult: {json.dumps(mcp_result, ensure_ascii=False)}\n\nRespond naturally in {language.value}.'
                            response = await self.llm_router.query_llm(prompt, language)
                        except:
                            # If LLM formatting fails, use result directly
                            response = json.dumps(mcp_result, ensure_ascii=False, indent=2)
                    
                    return {
                        "success": True,
                        "response": response,
                        "intent": intent.value,
                        "language": language.value,
                        "mode": "mcp",
                    }
                except Exception as mcp_error:
                    logger.warning("⚠️ MCP routing failed (%s), falling back to LLM", mcp_error)

        if intent in (Intent.SYMPTOM, Intent.MEDICAL_QUESTION):
            logger.info("⏳ Querying LLM directly (RAG disabled for performance) — %.1fs", (datetime.now() - start_time).total_seconds())
            response = await self.llm_router.query_llm(
                message, language,
                system_prompt=self._system_prompt(summary, language)
            )
            logger.info("✅ LLM response — %.1fs total", (datetime.now() - start_time).total_seconds())

        elif intent in (Intent.APPOINTMENT, Intent.DOCTOR_SEARCH):
            # ✅ Fallback for lower-confidence or failed MCP routing
            logger.info("⏳ Querying LLM — %.1fs", (datetime.now() - start_time).total_seconds())
            response = await self.llm_router.query_llm(
                message, language,
                system_prompt=self._system_prompt(summary, language)
            )
            logger.info("✅ LLM response — %.1fs total", (datetime.now() - start_time).total_seconds())

        elif intent == Intent.EMERGENCY:
            logger.info("🚨 Emergency intent — %.1fs", (datetime.now() - start_time).total_seconds())
            lang_key = {
                Language.ENGLISH: "en", Language.FRENCH: "fr", Language.ARABIC: "ar", Language.TUNISIAN: "tn"
            }.get(language, "en")
            return {
                "success":   True,
                "response":  EMERGENCY_RESPONSE.get(lang_key, EMERGENCY_RESPONSE["en"]),
                "intent":    "emergency",
                "language":  language.value,
                "emergency": True,
            }

        else:
            logger.info("⏳ Querying LLM (general) — %.1fs", (datetime.now() - start_time).total_seconds())
            response = await self.llm_router.query_llm(
                message, language,
                system_prompt=self._system_prompt(summary, language)
            )
            logger.info("✅ LLM response — %.1fs total", (datetime.now() - start_time).total_seconds())

        # Schedule memory update as background task (non-blocking)
        asyncio.create_task(self._async_update_memory_bg(user_id, message, response, summary))

        logger.info("📤 All done — %.1fs total", (datetime.now() - start_time).total_seconds())
        
        return {
            "success":  True,
            "response": response,
            "intent":   intent.value,
            "language": language.value,
            "mode":     "llm",  # ✅ RAG disabled for performance
        }
    
    async def _update_memory(self, user_id: str, question: str,
                               answer: str, current_summary: str) -> None:
        """
        Update memory asynchronously without blocking the response.
        Runs in background so main response isn't delayed.
        """
        if not self.rag or not self.rag.llm:
            return
        try:
            prompt = f"""You are a medical memory system.
Update the conversation summary with the new exchange.
Keep it under 200 words. Focus on medically relevant details only.

Existing summary:
{current_summary if current_summary else "No previous conversation."}

New exchange:
Patient: {question}
Assistant: {answer}

Updated summary (concise, medically focused):"""

            # Run LLM in background (don't wait for result)
            # This prevents blocking the response to the user
            logger.info("  🧠 Memory update scheduled (async)")
            
            # Use asyncio.create_task to run in background
            asyncio.create_task(self._async_update_memory(user_id, prompt))
        except Exception as e:
            logger.warning("⚠️ Memory update scheduling failed: %s", e)

    async def _async_update_memory(self, user_id: str, prompt: str) -> None:
        """Run expensive LLM call in background without blocking."""
        try:
            logger.info("  ⏳ Memory update processing (background)…")
            # ⚡ OPTIMIZATION: Skip expensive LLM call, just save Q&A
            # This was adding 30+ seconds to every query
            # Instead, save conversation in simple format
            current_summary = self.memory.load(user_id)
            # Simple append format instead of LLM-based summarization
            timestamp = datetime.now().isoformat()
            simple_update = f"\n[{timestamp}] {prompt[:200]}"
            self.memory.save(user_id, current_summary + simple_update)
            logger.info("  ✅ Memory updated (simplified)")
        except Exception as e:
            logger.warning("⚠️ Async memory update failed: %s", e)

    async def _async_update_memory_bg(self, user_id: str, question: str,
                                       answer: str, current_summary: str) -> None:
        """
        Background memory update - truly non-blocking.
        Called from asyncio.create_task so main response isn't delayed.
        """
        try:
            timestamp = datetime.now().isoformat()
            # Simple append - no expensive LLM summarization
            exchange = f"\n[{timestamp}] Q: {question[:100]}… → A: {answer[:100]}…"
            new_summary = (current_summary + exchange) if current_summary else exchange
            self.memory.save(user_id, new_summary)
            logger.info("  ✅ Memory updated (bg) — %.1f KB", len(new_summary) / 1024)
        except Exception as e:
            logger.warning("⚠️ Background memory update failed: %s", e)

    # ── RAG direct ────────────────────────────────────────────

    async def _handle_rag(self, data: Dict) -> Dict:
        question = data.get("question", "").strip()
        user_id  = data.get("user_id", "anonymous")

        if not question:
            return {"success": False, "error": "Question vide"}
        if not self._ready:
            return {"success": False, "error": "RAG non initialisé"}

        try:
            result  = self.rag.query(question)
            summary = self.memory.load(user_id)
            await self._update_memory(user_id, question, result.get("answer", ""), summary)
            return result
        except Exception as e:
            logger.error("❌ RAG query error: %s", e)
            return {"success": False, "error": str(e)}

    # ── Symptom ───────────────────────────────────────────────

    async def _handle_symptom(self, data: Dict) -> Dict:
        symptoms = data.get("symptoms", "").strip()
        age      = data.get("age")
        if not symptoms:
            return {"success": False, "error": "Symptômes vides"}
        result = SymptomChecker.analyze(symptoms, age)
        return {"success": True, **result}

    # ── Conversation history ──────────────────────────────────

    async def _handle_get_conversation(self, data: Dict) -> Dict:
        """Returns conversation summary for a user."""
        user_id = data.get("user_id", "anonymous")
        summary = self.memory.load(user_id)
        now     = datetime.now().isoformat()   # ✅ works now — no conflict
        return {
            "id":         user_id,
            "summary":    summary,
            "messages":   [],
            "created_at": now,
            "updated_at": now,
        }

    # ── Medical pipeline ──────────────────────────────────────

    async def _medical_pipeline(self, message: str, user_id: str,
                                  summary: str, language: Language,
                                  symptom_result: dict = None) -> str:
        """
        Medical pipeline for symptom/medical questions.
        symptom_result is passed in (already computed in parallel) to avoid re-computation.
        """
        pipeline_start = datetime.now()
        
        # Use pre-computed symptom result from parallel processing
        if symptom_result is None:
            symptom_result = SymptomChecker.analyze(message)
        
        logger.info("  📊 SymptomChecker analyzed — %.1fs", (datetime.now() - pipeline_start).total_seconds())
        symptom_context = ""

        if symptom_result.get("urgency"):
            lang_key = {
                Language.ENGLISH: "en", Language.FRENCH: "fr", Language.ARABIC: "ar", Language.TUNISIAN: "tn"
            }.get(language, "en")
            return EMERGENCY_RESPONSE.get(lang_key, EMERGENCY_RESPONSE["en"])

        if symptom_result.get("specialties"):
            specialties     = ", ".join(symptom_result["specialties"])
            symptom_context = f"\n[Spécialités suggérées: {specialties}]"

        if self._ready:
            try:
                enriched = message
                if summary:
                    enriched = f"[Contexte patient: {summary}]\n\nQuestion: {message}"
                
                rag_start = datetime.now()
                answer = self.rag.chain.invoke(enriched)
                logger.info("  🔍 RAG query completed — %.1fs", (datetime.now() - rag_start).total_seconds())

                # Detect RAG "not found" responses and fall back to LLM general knowledge
                RAG_NOT_FOUND_PHRASES = [
                    "je ne trouve pas cette information",
                    "i don't find this information",
                    "لا أجد هذه المعلومات",
                ]
                if not any(phrase in answer.lower() for phrase in RAG_NOT_FOUND_PHRASES):
                    logger.info("✅ RAG answered — returning RAG response (total: %.1fs)", (datetime.now() - pipeline_start).total_seconds())
                    return answer + symptom_context

                logger.info("  ⚠️ RAG had no relevant docs — falling back to LLM")

            except Exception as e:
                logger.error("  ❌ RAG pipeline error: %s", e)

        # Fallback: LLM general knowledge
        llm_start = datetime.now()
        logger.info("  🧠 Using LLM for: %s", message[:60])
        response = await self.llm_router.query_llm(
            message, language,
            system_prompt=self._system_prompt(summary, language)
        )
        logger.info("  💬 LLM response — %.1fs", (datetime.now() - llm_start).total_seconds())
        logger.info("✅ Pipeline complete — %.1fs total", (datetime.now() - pipeline_start).total_seconds())
        return response

    # ── Smart Routing ─────────────────────────────────────────

    def _is_retrieval_operation(self, tool_name: str) -> bool:
        """
        Check if this is a retrieval operation that should NOT use LLM formatting.
        Retrieval ops return data directly, no need for LLM summarization.
        """
        retrieval_operations = {
            # Appointment retrieval
            "appointment.get_by_patient",
            "appointment.get_by_doctor",
            "appointment.available_slots",
            
            # Patient data retrieval
            "patient.get",
            "patient.get_medical_history",
            "patient.vaccination_alerts",
            
            # Directory searches
            "directory.search",
            "directory.nearby",
            "directory.get_professional",
            "directory.pharmacies_garde",
            "directory.get_facility",
            
            # Doctor info retrieval
            "doctor.get_hours",
        }
        return tool_name in retrieval_operations

    def _determine_capability(self, message: str, intent: Intent) -> Optional[str]:
        """
        Intelligently determine which capability to call based on message context.
        Handles different operations (create, get, list, cancel, etc.) for same intent.
        """
        message_lower = message.lower()
        
        # ✅ APPOINTMENT INTENT routing
        if intent == Intent.APPOINTMENT:
            # Detection keywords for different operations
            get_keywords = ["show", "get", "list", "view", "all my", "see", "tell me", "display", "give me", "retrieve"]
            cancel_keywords = ["cancel", "delete", "remove", "postpone"]
            confirm_keywords = ["confirm", "accept", "agree"]
            available_keywords = ["available", "free", "slots", "times"]
            
            for keyword in get_keywords:
                if keyword in message_lower:
                    return "appointment.get_by_patient"
            
            for keyword in cancel_keywords:
                if keyword in message_lower:
                    return "appointment.cancel"
            
            for keyword in confirm_keywords:
                if keyword in message_lower:
                    return "appointment.confirm"
            
            for keyword in available_keywords:
                if keyword in message_lower:
                    return "appointment.available_slots"
            
            # Default to booking if no other operation detected
            return "appointment.create"
        
        # ✅ PATIENT_INFO INTENT routing
        if intent == Intent.PATIENT_INFO:
            # Patient operations
            history_keywords = ["history", "medical", "past"]
            allergy_keywords = ["allergy", "allergies", "allergen"]
            vaccination_keywords = ["vaccine", "vaccination", "shot", "immuniz"]
            treatment_keywords = ["treatment", "therapy", "drug"]
            
            for keyword in history_keywords:
                if keyword in message_lower:
                    return "patient.get_medical_history"
            
            for keyword in allergy_keywords:
                if keyword in message_lower:
                    return "patient.get"  # Will show allergies in patient record
            
            for keyword in vaccination_keywords:
                if keyword in message_lower:
                    return "patient.vaccination_alerts"
            
            for keyword in treatment_keywords:
                if keyword in message_lower:
                    return "patient.get_medical_history"
            
            # Default to general patient retrieval
            return "patient.get"
        
        # ✅ DOCTOR_SEARCH INTENT routing
        if intent == Intent.DOCTOR_SEARCH:
            nearby_keywords = ["near", "nearby", "close", "around"]
            hours_keywords = ["hours", "opening", "available", "when"]
            
            for keyword in nearby_keywords:
                if keyword in message_lower:
                    return "directory.nearby"
            
            for keyword in hours_keywords:
                if keyword in message_lower:
                    return "doctor.get_hours"
            
            return "directory.search"
        
        # ✅ PHARMACY INTENT routing
        if intent == Intent.PHARMACY:
            duty_keywords = ["duty", "24", "night", "open"]
            
            for keyword in duty_keywords:
                if keyword in message_lower:
                    return "directory.pharmacies_garde"
            
            return "directory.search"
        
        # ✅ EMERGENCY INTENT routing
        if intent == Intent.EMERGENCY:
            return "emergency.trigger"
        
        # ✅ MEDICATION INTENT routing
        if intent == Intent.MEDICATION:
            return "patient.add_treatment"
        
        # ✅ SYMPTOM INTENT routing
        if intent == Intent.SYMPTOM:
            return None  # Use LLM for symptom analysis
        
        return None

    # ── System prompt ─────────────────────────────────────────

    def _system_prompt(self, summary: str, language: Language) -> str:
        base = {
            Language.FRENCH: (
                "Tu es un assistant médical pour la région de Sfax, Tunisie. "
                "Tu es empathique, clair, et tu ne poses jamais de diagnostic. "
                "En cas d'urgence, donne immédiatement le 190."
            ),
            Language.ARABIC: (
                "أنت مساعد طبي لمنطقة صفاقس، تونس. "
                "أنت متعاطف وواضح ولا تضع تشخيصاً أبداً. "
                "في حالة الطوارئ، أعط الرقم 190 فوراً."
            ),
            Language.TUNISIAN: (
                "أنت مساعد طبي لمنطقة صفاقس. "
                "كون واضح ومتعاطف وما تعملش تشخيص أبداً. "
                "في الطوارئ، اعطي رقم 190 توا."
            ),
        }.get(language, "You are a medical assistant for Sfax, Tunisia.")

        if summary:
            base += f"\n\nPatient context: {summary}"

        return base


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = AssistantAgent()

    if not agent.setup():
        logger.error("❌ Setup failed — exiting")
        return

    logger.info("🔌 Connecting to MCP bus at %s", BUS_URL)

    while True:
        try:
            async with websockets.connect(BUS_URL) as ws:
                await ws.send(json.dumps({
                    "type": "register",
                    "service": {
                        "service_id":   SERVICE_ID,
                        "type":         "agent",
                        "capabilities": CAPABILITIES,
                        "description":  "Agent IA médical principal — RAG + SymptomChecker",
                    }
                }))
                logger.info("✅ Registered on bus as '%s'", SERVICE_ID)

                async for raw in ws:
                    try:
                        msg = json.loads(raw)
                    except json.JSONDecodeError:
                        continue

                    msg_type = msg.get("type")

                    if msg_type == "registered":
                        logger.info("🎉 Bus confirmed registration")
                        continue

                    if msg_type == "request":
                        correlation_id = msg.get("correlation_id")
                        payload        = msg.get("payload", {})
                        capability     = payload.get("capability", "")
                        data           = payload.get("data", {})

                        logger.info("📨 Request: %s", capability)

                        try:
                            result = await agent.handle(capability, data)
                        except asyncio.TimeoutError:
                            logger.error("⏱️ Handler timeout")
                            result = {"success": False, "error": "Handler timeout"}
                        except Exception as e:
                            logger.error("❌ Handler error: %s", e)
                            result = {"success": False, "error": str(e)}

                        try:
                            # 🔧 FIX: Send response with error handling
                            response_msg = {
                                "type":           "response",
                                "correlation_id": correlation_id,
                                "payload":        result,
                            }
                            await ws.send(json.dumps(response_msg))
                            logger.info("  ✓ Response sent successfully (corr_id: %s)", correlation_id)
                            
                            # 🔧 CRITICAL: Give a small moment for transmission to complete
                            # This prevents the response from being lost if connection drops immediately
                            await asyncio.sleep(0.1)
                            
                        except Exception as e:
                            logger.error("❌ Failed to send response: %s", e)
                            break  # Exit loop if we can't send, will reconnect
                        continue

                    if msg_type == "ping":
                        try:
                            await ws.send(json.dumps({"type": "pong"}))
                        except Exception as e:
                            logger.warning("⚠️ Failed to send pong: %s", e)
                        continue

        except asyncio.CancelledError:
            logger.info("⏹️ Connection cancelled")
            break
        except websockets.exceptions.ConnectionClosed:
            logger.warning("🔌 Bus disconnected — retrying in 5s")
            await asyncio.sleep(5)
        except OSError:
            logger.warning("🔌 Bus unreachable — retrying in 5s")
            await asyncio.sleep(5)
        except Exception as e:
            logger.error("❌ Unexpected error: %s", e)
            await asyncio.sleep(5)


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("👋 Agent stopped")