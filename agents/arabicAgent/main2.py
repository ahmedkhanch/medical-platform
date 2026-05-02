"""
agents/arabicAgent/main2.py
Agent spécialisé arabe/tunisien — connecté au bus MCP via WebSocket.

Capabilities :
  - language.detect
  - tunisian.normalize
  - arabic.translate
  - sentiment.analyze
  - entity.extract
  - tunisian.to.msa
  - msa.to.tunisian
"""

import asyncio
import json
import logging
import os
import re
import uuid
from datetime import datetime
from typing import Dict, Any, List, Optional

import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("arabic_agent")

BUS_URL      = os.getenv("MCP_BUS_URL", "ws://localhost:8765")
SERVICE_ID   = f"arabic_agent_{uuid.uuid4().hex[:8]}"
CAPABILITIES = [
    "language.detect",
    "tunisian.normalize",
    "arabic.translate",
    "sentiment.analyze",
    "entity.extract",
    "tunisian.to.msa",
    "msa.to.tunisian",
]


# ══════════════════════════════════════════════════════════════
# ARABIC SPECIALIST AGENT  (business logic — unchanged)
# ══════════════════════════════════════════════════════════════

class ArabicSpecialistAgent:
    def __init__(self):
        self.tunisian_dict = {
            'آهلا': 'bonjour', 'مرحبا': 'bonjour', 'سلام': 'salut',
            'صباح الخير': 'bonjour',
            'شنو': 'quoi', 'شنية': 'quoi', 'علاش': 'pourquoi',
            'وقتاش': 'quand', 'فين': 'où', 'كيفاش': 'comment',
            'قداش': 'combien',
            'فيسع': 'vite', 'توا': 'maintenant', 'طارئ': 'urgence',
            'سخانة': 'fièvre', 'كحة': 'toux', 'راسي': 'tête',
            'كرشي': 'ventre', 'ضهري': 'dos', 'يدي': 'main', 'رجلي': 'jambe',
            'طبيب': 'médecin', 'دكتور': 'docteur',
            'صيدلية': 'pharmacie', 'مستشفى': 'hôpital', 'دواء': 'médicament',
        }

        self.medical_terms = {
            'symptoms': {
                'حمى': 'fever', 'سخانة': 'fever',
                'كحة': 'cough', 'سعال': 'cough',
                'صداع': 'headache', 'راسي': 'headache',
                'غثيان': 'nausea', 'تقيأ': 'vomiting',
                'اسهال': 'diarrhea', 'إمساك': 'constipation',
            },
            'body_parts': {
                'راس': 'head', 'صدر': 'chest',
                'بطن': 'stomach', 'كرش': 'stomach',
                'ظهر': 'back', 'ضهر': 'back',
                'يد': 'hand', 'رجل': 'leg',
                'عين': 'eye', 'فم': 'mouth',
            },
            'medications': {
                'دواء': 'medication',
                'باراسيتامول': 'paracetamol',
                'aspirine': 'aspirin',
                'metformine': 'metformin',
            },
        }

        self._tn_to_msa_rules = [
            (r'شنو',        'ماذا'),
            (r'شنية',       'ماذا'),
            (r'علاش',       'لماذا'),
            (r'فمة',        'يوجد'),
            (r'برشا',       'كثيراً'),
            (r'توا',        'الآن'),
            (r'فيسع',       'بسرعة'),
            (r'شنو أحوالك', 'كيف حالك'),
            (r'آهلا',       'مرحبا'),
        ]
        self._msa_to_tn_rules = [(r, t) for t, r in self._tn_to_msa_rules]

    async def detect_language(self, text: str) -> Dict:
        if not text.strip():
            return {'language': 'unknown', 'confidence': 0.0}
        arabic_chars  = len(re.findall(r'[\u0600-\u06FF]', text))
        total_chars   = len(text.strip())
        arabic_ratio  = arabic_chars / total_chars if total_chars > 0 else 0.0
        tunisian_score = sum(1 for w in self.tunisian_dict if w in text)

        if tunisian_score >= 3:
            return {'language': 'tunisian', 'confidence': min(0.6 + tunisian_score * 0.05, 0.99)}
        if arabic_ratio > 0.5:
            return {'language': 'tunisian' if tunisian_score >= 1 else 'arabic',
                    'confidence': round(arabic_ratio, 3)}
        if arabic_ratio > 0.2:
            return {'language': 'mixed', 'confidence': 0.6}
        return {'language': 'french', 'confidence': 0.9}

    async def normalize_tunisian(self, text: str) -> Dict:
        normalized = text
        for tn_word, fr_word in self.tunisian_dict.items():
            normalized = normalized.replace(tn_word, fr_word)
        return {'original': text, 'normalized': normalized, 'language': 'french'}

    async def analyze_sentiment(self, text: str) -> Dict:
        positive_words = ['جيد', 'بخير', 'ممتاز', 'شكرا', 'مرحبا', 'bravo', 'merci', 'bien']
        negative_words = ['وجع', 'ألم', 'مريض', 'خايف', 'mal', 'douleur', 'peur', 'grave']
        text_lower = text.lower()
        pos = sum(1 for w in positive_words if w in text_lower)
        neg = sum(1 for w in negative_words if w in text_lower)
        if neg > pos:
            sentiment, score = 'negative', -min(neg * 0.3, 1.0)
        elif pos > neg:
            sentiment, score = 'positive', min(pos * 0.3, 1.0)
        else:
            sentiment, score = 'neutral', 0.0
        return {'sentiment': sentiment, 'score': score,
                'positive_count': pos, 'negative_count': neg}

    async def extract_medical_entities(self, text: str) -> Dict:
        entities = {'symptoms': [], 'body_parts': [], 'medications': [], 'urgency': False}
        urgency_words = ['طارئ', 'فيسع', '190', 'urgence', 'urgent']
        entities['urgency'] = any(w in text for w in urgency_words)
        for category, terms in self.medical_terms.items():
            for term, english in terms.items():
                if term in text:
                    entities[category].append({'term': term, 'english': english})
        return {'success': True, 'entities': entities}

    async def tunisian_to_msa(self, text: str) -> Dict:
        result = text
        for pattern, replacement in self._tn_to_msa_rules:
            result = re.sub(pattern, replacement, result)
        return {'original': text, 'converted': result,
                'from': 'tunisian', 'to': 'modern_standard_arabic'}

    async def msa_to_tunisian(self, text: str) -> Dict:
        result = text
        for pattern, replacement in self._msa_to_tn_rules:
            result = re.sub(pattern, replacement, result)
        return {'original': text, 'converted': result,
                'from': 'modern_standard_arabic', 'to': 'tunisian'}


# ══════════════════════════════════════════════════════════════
# REQUEST HANDLER
# ══════════════════════════════════════════════════════════════

async def handle_request(agent: ArabicSpecialistAgent,
                          capability: str, data: Dict) -> Dict:
    try:
        text = data.get('text', '')
        if capability == "language.detect":
            return await agent.detect_language(text)
        if capability == "tunisian.normalize":
            return await agent.normalize_tunisian(text)
        if capability == "sentiment.analyze":
            return await agent.analyze_sentiment(text)
        if capability == "entity.extract":
            return await agent.extract_medical_entities(text)
        if capability == "tunisian.to.msa":
            return await agent.tunisian_to_msa(text)
        if capability == "msa.to.tunisian":
            return await agent.msa_to_tunisian(text)
        return {"success": False, "error": f"Capability inconnue: {capability}"}
    except Exception as e:
        logger.error("❌ Handler error [%s]: %s", capability, e)
        return {"success": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = ArabicSpecialistAgent()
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
                        "description":  "Agent spécialisé arabe/tunisien",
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
                        payload    = msg.get("payload", {})
                        capability = payload.get("capability", "")
                        data       = payload.get("data", {})
                        logger.info("📨 Request: %s", capability)
                        result = await handle_request(agent, capability, data)
                        await ws.send(json.dumps({
                            "type":           "response",
                            "correlation_id": msg.get("correlation_id"),
                            "payload":        result,
                        }))

                    if msg_type == "ping":
                        await ws.send(json.dumps({"type": "pong"}))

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