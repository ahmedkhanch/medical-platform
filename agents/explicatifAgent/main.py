"""
agents/explicatifAgent/main.py
Agent explicatif — traduit les résultats CNN en langage patient.
Connecté au bus MCP via WebSocket.

Capabilities :
  - explain.result
  - explain.term
  - explain.faq
  - explain.report
"""

import asyncio
import json
import logging
import os
import uuid
from typing import Dict, Any, List, Optional

import websockets
import requests

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("explicatif_agent")

BUS_URL      = os.getenv("MCP_BUS_URL",    "ws://localhost:8765")
OLLAMA_URL   = os.getenv("OLLAMA_URL",     "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL_FR","mistral:7b-instruct")
SERVICE_ID   = "explicatif_agent"
CAPABILITIES = [
    "explain.result",
    "explain.term",
    "explain.faq",
    "explain.report",
]


# ══════════════════════════════════════════════════════════════
# EXPLANATORY AGENT
# ══════════════════════════════════════════════════════════════

class ExplanatoryAgent:

    def _call_llm(self, prompt: str) -> str:
        try:
            response = requests.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": OLLAMA_MODEL, 
                    "prompt": prompt, 
                    "stream": False,
                    "num_predict": 300,  # ⚡ Limit explanations to 300 tokens
                    "temperature": 0.3,
                    "top_p": 0.85,
                },
                timeout=60,
            )
            if response.status_code == 200:
                return response.json().get("response", "").strip()
            logger.error("❌ LLM status %d", response.status_code)
            return self._get_fallback_explanation()
        except requests.exceptions.Timeout:
            logger.error("❌ LLM timeout")
            return self._get_fallback_explanation()
        except requests.exceptions.ConnectionError:
            logger.error("❌ LLM connexion refusée")
            return self._get_fallback_explanation()
        except Exception as e:
            logger.error("❌ LLM inattendu : %s", e)
            return self._get_fallback_explanation()

    def _get_fallback_explanation(self) -> str:
        return (
            "Le service d'explication automatique est temporairement indisponible.\n\n"
            "Ce que signifie votre résultat :\n"
            "- Résultat normal : l'image ne montre pas de signe de tumeur.\n"
            "- Résultat anormal : l'image montre des zones qui méritent attention.\n\n"
            "Pour une interprétation précise, veuillez consulter votre médecin."
        )

    def _get_next_steps(self, is_tumor: bool, confidence: float) -> str:
        if is_tumor:
            if confidence > 0.85:
                return "Consultez un neurologue dans les plus brefs délais."
            elif confidence > 0.65:
                return "Prenez rendez-vous avec votre médecin traitant pour discuter de ces résultats."
            else:
                return "Le résultat est incertain. Consultez votre médecin pour une seconde analyse."
        else:
            if confidence > 0.85:
                return "Continuez vos contrôles médicaux réguliers."
            else:
                return "Résultat probablement normal. Votre médecin pourra confirmer lors du prochain contrôle."

    def explain_result(self, prediction: int, confidence: float,
                        patient_name: Optional[str] = None) -> Dict:
        is_tumor    = prediction == 1
        result_text = "une possible tumeur" if is_tumor else "pas de tumeur"
        patient_line = f"- Patient : {patient_name}" if patient_name else ""

        prompt = f"""
Tu es un assistant médical empathique qui explique les résultats d'analyse
à des patients. Utilise un langage SIMPLE, SANS JARGON MÉDICAL.

CONTEXTE :
- Une analyse d'IRM cérébrale a été réalisée par un système automatisé
- Résultat détecté : {result_text}
- Niveau de confiance du système : {confidence:.1%}
{patient_line}

INSTRUCTIONS :
1. Commence par une phrase rassurante
2. Explique le résultat simplement, sans dire que c'est un diagnostic
3. N'utilise pas de termes médicaux complexes
4. Rappelle que seul un médecin peut interpréter ces résultats
5. Termine par la recommandation adaptée

{"RECOMMANDATION : conseille de prendre rendez-vous rapidement avec un médecin ou neurologue." if is_tumor else "RECOMMANDATION : rappelle l'importance des contrôles réguliers."}

TON : Calme, rassurant, bienveillant
LONGUEUR : 8 à 10 phrases maximum
LANGUE : Français simple
"""
        explanation = self._call_llm(prompt)
        return {
            "success":      True,
            "prediction":   "TUMEUR" if is_tumor else "NORMAL",
            "confidence":   confidence,
            "explanation":  explanation,
            "patient_name": patient_name,
            "disclaimer":   "⚠️ Ceci est une explication automatisée. Seul un médecin peut poser un diagnostic.",
            "next_steps":   self._get_next_steps(is_tumor, confidence),
        }

    def explain_term(self, medical_term: str) -> Dict:
        if not medical_term.strip():
            return {"success": False, "error": "Terme vide"}
        prompt = f"""
Explique le terme médical suivant à un patient sans connaissances médicales.
Utilise des métaphores de la vie quotidienne.

Terme médical : {medical_term.strip()}

Règles :
- Maximum 3 phrases
- Zéro jargon médical
- Commence directement par l'explication
- Langue : français simple
"""
        return {"success": True, "term": medical_term, "explanation": self._call_llm(prompt)}

    def generate_faq(self, questions: List[str]) -> Dict:
        if not questions:
            return {"success": False, "error": "Aucune question fournie"}
        responses = []
        for question in questions:
            if not isinstance(question, str) or not question.strip():
                continue
            prompt = f"""
Un patient pose cette question après avoir reçu le résultat de son IRM :
"{question.strip()}"

Réponds de façon empathique et rassurante, sans jargon médical,
en rappelant toujours que le médecin est le seul à pouvoir confirmer.
Maximum 4 phrases. Langue : français simple.
"""
            responses.append({"question": question.strip(), "answer": self._call_llm(prompt)})
        return {"success": True, "responses": responses}

    def translate_report(self, medical_report: str) -> Dict:
        if not medical_report.strip():
            return {"success": False, "error": "Rapport vide"}
        prompt = f"""
Voici un rapport médical technique. Réécris-le en français simple
pour qu'un patient sans connaissances médicales puisse le comprendre.

RAPPORT ORIGINAL :
{medical_report.strip()}

RÈGLES :
- Remplace chaque terme médical par une explication simple
- Garde la structure (paragraphes)
- Ne supprime aucune information importante
- Ajoute à la fin : "Parlez-en à votre médecin pour toute question."
"""
        return {"success": True, "simplified_report": self._call_llm(prompt)}


# ══════════════════════════════════════════════════════════════
# REQUEST HANDLER
# ══════════════════════════════════════════════════════════════

async def handle_request(agent: ExplanatoryAgent,
                          capability: str, data: Dict) -> Dict:
    try:
        if capability == "explain.result":
            return await asyncio.to_thread(
                agent.explain_result,
                data.get("prediction", 0),
                data.get("confidence", 0.0),
                data.get("patient_name"),
            )
        if capability == "explain.term":
            return await asyncio.to_thread(
                agent.explain_term,
                data.get("term", ""),
            )
        if capability == "explain.faq":
            return await asyncio.to_thread(
                agent.generate_faq,
                data.get("questions", []),
            )
        if capability == "explain.report":
            return await asyncio.to_thread(
                agent.translate_report,
                data.get("report", ""),
            )
        return {"success": False, "error": f"Capability inconnue: {capability}"}
    except Exception as e:
        logger.error("❌ Handler error [%s]: %s", capability, e)
        return {"success": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = ExplanatoryAgent()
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
                        "description":  "Agent explicatif — traduit les résultats CNN en langage patient",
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