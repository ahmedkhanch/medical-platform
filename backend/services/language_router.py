"""
backend/services/language_router.py
Routeur linguistique : détection langue, intention, choix LLM.
"""

import json
import logging
import os
import re
import asyncio
from typing import Dict, Any, Tuple, Optional
from enum import Enum

import aiohttp

logger = logging.getLogger(__name__)


# ══════════════════════════════════════════════════════════════
# ENUMS
# ══════════════════════════════════════════════════════════════

class Language(Enum):
    ENGLISH  = "english"
    TUNISIAN = "tunisian"
    ARABIC   = "arabic"
    FRENCH   = "french"
    MIXED    = "mixed"
    UNKNOWN  = "unknown"


class Intent(Enum):
    GENERAL_QUESTION = "general_question"
    MEDICAL_QUESTION = "medical_question"
    APPOINTMENT      = "appointment"
    EMERGENCY        = "emergency"
    DOCTOR_SEARCH    = "doctor_search"
    PHARMACY         = "pharmacy"
    PATIENT_INFO     = "patient_info"
    MEDICATION       = "medication"
    SYMPTOM          = "symptom"


# ══════════════════════════════════════════════════════════════
# LANGUAGE ROUTER
# ══════════════════════════════════════════════════════════════

class LanguageRouter:
    TUNISIAN_PATTERNS = {
        "question_words": ["شنو", "شنية", "علاش", "وقتاش", "فين", "كيفاش"],
        "greetings":      ["آهلا", "آسلم", "صباح", "مساء", "سلام"],
        "medical":        ["عندي", "يوجعني", "سخانة", "كحة", "راسي", "كرشي", "ضهري"],
        "urgency":        ["فيسع", "توا", "طارئ", "190", "مساعدة"],
        "particles":      ["برشا", "شوية", "برك", "ياخي", "هكة"],
    }

    ENGLISH_PATTERNS = {
        "common_words": [
            "i'm", "have", "having", "the", "is", "are", "to", "be", "do", "does",
            "what", "where", "why", "how", "when", "which", "who", "can", "could",
            "would", "should", "will", "has", "had", "been", "being", "my", "your",
            "his", "her", "its", "our", "their", "headache", "pain", "symptom",
            "doctor", "medicine", "hospital", "appointment", "help", "need",
        ],
        "contractions": ["'m", "'s", "'d", "'ll", "'ve", "'re", "n't", "'t"],
    }

    INTENT_KEYWORDS = {
        Intent.APPOINTMENT:   {
            "fr": ["rendez-vous","rdv","réserver","booking"], 
            "ar": ["موعد","حجز"], 
            "tn": ["موعد","نشوف"], 
            "en": ["appointment","book","schedule","reserve","meeting",
                   "monday","tuesday","wednesday","thursday","friday","saturday","sunday",  # Days
                   "lundi","mardi","mercredi","jeudi","vendredi","samedi","dimanche",     # Days FR
                   "tomorrow","next week","same time","reschedule","postpone","change","cancel","confirm"]    # Time-related & actions
        },
        Intent.EMERGENCY:     {"fr": ["urgence","sos","190","ambulance"], "ar": ["طارئ","إسعاف"], "tn": ["طارئ","فيسع","190"], "en": ["emergency","sos","ambulance","urgent","critical"]},
        Intent.DOCTOR_SEARCH: {"fr": ["trouver","cherche","médecin","spécialiste","cardiologue","neurologue","dermatologue","ophtalmologue","pédiatre","psychiatre","gynécologue","urologue","orthopédiste","sfax","tunis","djerba","sousse"], "ar": ["طبيب","دكتور","أخصائي"], "tn": ["دكتور","طبيب","أخصائي"], "en": ["doctor","find","search","specialist","looking for","near","nearby","cardiologist","neurologist","dermatologist","ophthalmologist","pediatrician"]},
        Intent.PHARMACY:      {"fr": ["pharmacie","médicament","pharmacien"], "ar": ["صيدلية","دواء"], "tn": ["صيدلية","دواء"], "en": ["pharmacy","medicine","drug","prescription","pharmacist","pharmacies"]},
        Intent.PATIENT_INFO:  {"fr": ["mon dossier","mes analyses","dossier médical","historique"], "ar": ["ملفي","تحاليل","سجلي"], "tn": ["ملفي","سجلي","عندي"], "en": ["my records","my file","medical history","results","allergies","treatments","vaccinations","my appointments","show me","tell me","give me"]},
        Intent.MEDICATION:    {"fr": ["traitement","effets secondaires","médicaments"], "ar": ["علاج","دواء","أدوية"], "tn": ["علاج","دواء"], "en": ["treatment","medication","side effects","medicine","drug","prescription"]},
        Intent.SYMPTOM:       {"fr": ["symptôme","douleur","fièvre","toux"], "ar": ["أعراض","الم","حمى"], "tn": ["وجع","سخانة","كحة"], "en": ["symptom","pain","fever","cough","feeling","ache","hurt"]},
    }

    _LANG_KEY: Dict[Language, str] = {
        Language.ENGLISH:  "en",
        Language.TUNISIAN: "tn",
        Language.ARABIC:   "ar",
        Language.FRENCH:   "fr",
        Language.MIXED:    "fr",
        Language.UNKNOWN:  "fr",
    }

    @classmethod
    async def detect_language(cls, text: str) -> Tuple[Language, float]:
        if not text or len(text.strip()) < 2:
            return Language.UNKNOWN, 0.0

        text_lower = text.lower()
        arabic_chars  = len(re.findall(r"[\u0600-\u06FF]", text))
        total_chars   = len(text.strip())
        arabic_ratio  = arabic_chars / total_chars if total_chars > 0 else 0.0

        # Check for Tunisian patterns (highest priority)
        tunisian_score = sum(
            1 for words in cls.TUNISIAN_PATTERNS.values() for w in words if w in text_lower
        )

        if tunisian_score >= 3:
            return Language.TUNISIAN, min(0.6 + tunisian_score * 0.05, 0.99)
        
        # Check for pure Arabic script
        if arabic_ratio > 0.5:
            return (Language.TUNISIAN, 0.7) if tunisian_score >= 1 else (Language.ARABIC, round(arabic_ratio, 3))
        
        # Check for mixed Tunisian/Arabic
        if arabic_ratio > 0.2:
            return Language.MIXED, 0.6
        
        # Check for English patterns (contractions, common words)
        english_contractions = sum(1 for c in cls.ENGLISH_PATTERNS["contractions"] if c in text_lower)
        english_words = sum(1 for w in cls.ENGLISH_PATTERNS["common_words"] if w in text_lower)
        english_score = english_contractions * 2 + english_words  # Double weight for contractions
        
        # Check for French patterns (very basic - helps distinguish from English)
        french_words = ["je", "suis", "vais", "est", "ont", "que", "où", "quoi", "pourquoi", "comment", "vous"]
        french_score = sum(1 for w in french_words if f" {w} " in f" {text_lower} ")
        
        # English detected if: has contractions OR significant English words AND lower French score
        if english_contractions >= 1 or (english_score >= 2 and french_score < 2):
            confidence = min(0.5 + english_score * 0.1, 0.95)
            return Language.ENGLISH, confidence
        
        # Default to French (for backward compatibility with medical context)
        return Language.FRENCH, 0.85

    @classmethod
    async def detect_intent(cls, text: str, language: Language) -> Tuple[Intent, float]:
        text_lower  = text.lower()
        lang_key    = cls._LANG_KEY.get(language, "fr")
        max_score   = 0.0
        best_intent = Intent.GENERAL_QUESTION

        for intent, kw_by_lang in cls.INTENT_KEYWORDS.items():
            for kw in kw_by_lang.get(lang_key, []):
                if kw in text_lower or kw in text:
                    score = 0.9 if len(kw) > 3 else 0.8
                    if score > max_score:
                        max_score   = score
                        best_intent = intent

        if max_score == 0.0:
            return Intent.MEDICAL_QUESTION, 0.6
        return best_intent, max_score

    @classmethod
    async def is_emergency(cls, text: str, language: Language) -> Tuple[bool, float]:
        kw_map = {
            "fr": ["urgence","urgent","sos","ambulance","190","grave","saignement","inconscient"],
            "ar": ["طارئ","طارئة","مساعدة","إسعاف","خطر"],
            "tn": ["طارئ","فيسع","190","مساعدة","خطر"],
        }
        lang_key   = cls._LANG_KEY.get(language, "fr")
        text_lower = text.lower()
        for kw in kw_map.get(lang_key, []):
            if kw in text_lower or kw in text:
                return True, 0.95
        return False, 0.0


# ══════════════════════════════════════════════════════════════
# LLM ROUTER
# ══════════════════════════════════════════════════════════════

class LLMRouter:
    def __init__(self):
        ollama_url = os.getenv("OLLAMA_URL", "http://localhost:11434")

        self.models = {
            Language.ENGLISH:  {"name": os.getenv("OLLAMA_MODEL_EN", "mistral:7b-instruct"), "url": ollama_url, "temperature": 0.3},
            Language.TUNISIAN: {"name": os.getenv("OLLAMA_MODEL_AR", "qwen:7b"),           "url": ollama_url, "temperature": 0.3},
            Language.ARABIC:   {"name": os.getenv("OLLAMA_MODEL_AR", "qwen:7b"),           "url": ollama_url, "temperature": 0.3},
            Language.FRENCH:   {"name": os.getenv("OLLAMA_MODEL_FR", "mistral:7b-instruct"), "url": ollama_url, "temperature": 0.3},
            Language.MIXED:    {"name": os.getenv("OLLAMA_MODEL",    "mistral:7b-instruct"), "url": ollama_url, "temperature": 0.3},
            Language.UNKNOWN:  {"name": os.getenv("OLLAMA_MODEL_FR", "mistral:7b-instruct"), "url": ollama_url, "temperature": 0.3},
        }
        self._session: Optional[aiohttp.ClientSession] = None

    @property
    async def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # ✅ OPTIMIZATION: Increased timeout for LLM queries
            # Medical context: LLMs can be slow, allow 2 minutes max
            # Mistral 7B typically responds in 10-30s, set limit to 120s for safety
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=120, connect=10)  # ⬇️ 30s → 120s
            )
        return self._session

    async def query_llm(self, prompt: str, language: Language,
                         system_prompt: Optional[str] = None) -> str:
        cfg      = self.models.get(language, self.models[Language.FRENCH])
        messages = []

        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        try:
            sess = await self.session
            # ✅ Add asyncio timeout wrapper (120s max for query - mistral can be slow)
            async with asyncio.timeout(120):  # Timeout after 120 seconds (2 minutes)
                async with sess.post(
                    f"{cfg['url']}/api/chat",
                    json={
                        "model":    cfg["name"],
                        "messages": messages,
                        "stream":   False,
                        "options":  {"temperature": cfg["temperature"]},
                    },
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        return data.get("message", {}).get("content", "").strip()
                    logger.error("❌ LLM status %d for model %s", resp.status, cfg["name"])
                    return await self._fallback(language)

        except asyncio.TimeoutError:
            logger.error("❌ LLM Timeout (120s limit reached) — %s", cfg["name"])
            return await self._fallback(language)
        except aiohttp.ClientConnectionError as e:
            logger.error("❌ Connexion Ollama : %s", e)
            return await self._fallback(language)
        except Exception as e:
            logger.error("❌ LLM inattendu : %s", e)
            return await self._fallback(language)

    async def _fallback(self, language: Language) -> str:
        return {
            Language.ENGLISH:  "Sorry, the service is currently unavailable.",
            Language.TUNISIAN: "آسف، الخدمة مش متاحة توا. جرب بعد شوية.",
            Language.ARABIC:   "عذرًا، الخدمة غير متاحة حاليًا.",
            Language.FRENCH:   "Désolé, le service n'est pas disponible.",
            Language.MIXED:    "Désolé, le service n'est pas disponible.",
            Language.UNKNOWN:  "Service unavailable.",
        }.get(language, "Désolé, le service n'est pas disponible.")

    async def close(self):
        if self._session and not self._session.closed:
            await self._session.close()


# ══════════════════════════════════════════════════════════════
# TOOL SELECTOR
# ══════════════════════════════════════════════════════════════

class ToolSelector:
    def __init__(self, llm_router: LLMRouter):
        self.llm_router = llm_router
        self.tools = {
            "appointment.create":             "Créer un rendez-vous",
            "appointment.check_availability": "Vérifier disponibilités",
            "doctor.search":                  "Rechercher un médecin",
            "pharmacy.find":                  "Trouver une pharmacie",
            "emergency.sos":                  "Déclencher alerte SOS",
            "patient.info":                   "Infos patient",
            "symptom.analyze":                "Analyser symptômes (sans diagnostic)",
        }

    async def select_tool(self, message: str, language: Language,
                           user_context: Dict) -> Tuple[Optional[str], Dict]:
        tools_desc = "\n".join(f"- {t}: {d}" for t, d in self.tools.items())
        prompt_text = (
            f'Message : "{message}"\nLangue : {language.value}\n\n'
            f"Outils :\n{tools_desc}\n\n"
            'Réponds UNIQUEMENT en JSON : {"tool": "nom", "params": {}} '
            'ou {"tool": null}'
        )

        response = await self.llm_router.query_llm(prompt_text, Language.FRENCH)

        try:
            match = re.search(r"\{.*\}", response, re.DOTALL)
            if match:
                decision = json.loads(match.group())
                tool     = decision.get("tool")
                params   = decision.get("params", {})
                if tool and tool in self.tools:
                    logger.info("🔧 Outil sélectionné : %s", tool)
                    return tool, params
            return None, {}
        except (json.JSONDecodeError, AttributeError) as e:
            logger.error("❌ Parsing décision LLM : %s", e)
            return None, {}
        except Exception as e:
            logger.error("❌ ToolSelector inattendu : %s", e)
            return None, {}