"""
agents/rapportAgent/main.py
Agent de génération de rapports médicaux — connecté au bus MCP via WebSocket.
Reçoit le résultat de predict.py (CNN + Grad-CAM) et génère un rapport médical.

Capabilities :
  - rapport.generate       : génère un rapport depuis une image IRM
  - rapport.from_prediction: génère un rapport depuis un résultat CNN déjà calculé
  - rapport.get            : récupère un rapport existant par ID

Pipeline pour rapport.generate :
  1. Appelle MRIPredictor.predict_with_gradcam() sur l'image
  2. Génère le rapport médical via Mistral
  3. Sauvegarde le rapport + overlay Grad-CAM
  4. Retourne rapport + chemin overlay
"""

import asyncio
import base64
import json
import logging
import os
import sys
import uuid
from datetime import datetime
from typing import Dict, List, Optional, Any
from pathlib import Path

import websockets
import requests

# ── Setup logging FIRST ──────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("rapport_agent")

# ── Import predict.py ─────────────────────────────────────────
_PREDICT_PATHS = [
    Path(__file__).parent.parent.parent / "core" / "brainTumorSegmentationTool" / "predict.py",
    Path(__file__).parent.parent.parent / "app" / "tools" / "brainTumorSegmentationTool" / "predict.py",
]
_PREDICT_DIR = None
for _p in _PREDICT_PATHS:
    if _p.exists():
        _PREDICT_DIR = str(_p.parent)
        break

if _PREDICT_DIR:
    sys.path.insert(0, _PREDICT_DIR)
    try:
        from predict import MRIPredictor
        _PREDICTOR_AVAILABLE = True
    except ImportError as e:
        logger.error(f"Failed to import MRIPredictor: {e}")
        _PREDICTOR_AVAILABLE = False
else:
    _PREDICTOR_AVAILABLE = False

if _PREDICT_DIR and _PREDICTOR_AVAILABLE:
    logger.info("✅ MRIPredictor importé depuis %s", _PREDICT_DIR)
else:
    logger.warning("⚠️ MRIPredictor non disponible")

# ── Configuration ─────────────────────────────────────────────
BUS_URL      = os.getenv("MCP_BUS_URL",    "ws://localhost:8765")
OLLAMA_URL   = os.getenv("OLLAMA_URL",     "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL_FR","mistral:7b-instruct")
# 💡 For faster generation on CPU, try: neural-chat:7b-v3 or phi:2.2b (requires: ollama pull <model>)
MODEL_PATH   = os.getenv("CNN_MODEL_PATH", "data/models/resnet_tumor_classifier.pth")
REPORTS_DIR  = "data/reports"
OVERLAYS_DIR = "data/overlays"
SERVICE_ID   = "rapport_agent"
CAPABILITIES = [
    "rapport.generate",
    "rapport.from_prediction",
    "rapport.get",
]


# ══════════════════════════════════════════════════════════════
# RAPPORT AGENT
# ══════════════════════════════════════════════════════════════

class RapportAgent:
    def __init__(self):
        os.makedirs(REPORTS_DIR, exist_ok=True)
        os.makedirs(OVERLAYS_DIR, exist_ok=True)

        self.reports: Dict[str, Dict] = self._load_reports()
        self.predictor = None
        self.ollama_ready = False

        # Check Ollama availability
        self._check_ollama_health()

        if _PREDICTOR_AVAILABLE and os.path.exists(MODEL_PATH):
            try:
                self.predictor = MRIPredictor(MODEL_PATH)
                logger.info("✅ MRIPredictor chargé depuis %s", MODEL_PATH)
            except Exception as e:
                logger.warning("⚠️ MRIPredictor non disponible: %s", e)
        else:
            logger.warning(
                "⚠️ MRIPredictor non disponible — "
                "predict.py introuvable ou modèle manquant (%s)", MODEL_PATH
            )

        logger.info("✅ RapportAgent initialisé")

    def _check_ollama_health(self):
        """Check if Ollama is running and pull the model if needed."""
        try:
            logger.info(f"🔍 Vérification Ollama à {OLLAMA_URL}...")
            response = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
            
            if response.status_code == 200:
                tags = response.json().get("models", [])
                model_names = [m.get("name", "") for m in tags]
                
                if any(OLLAMA_MODEL in name for name in model_names):
                    logger.info(f"✅ Ollama prêt — Modèle {OLLAMA_MODEL} disponible")
                    self.ollama_ready = True
                else:
                    logger.warning(f"⚠️ Modèle {OLLAMA_MODEL} non trouvé. Modèles disponibles: {model_names}")
                    logger.info(f"📥 Tentative de téléchargement du modèle {OLLAMA_MODEL}...")
                    self._pull_model()
            else:
                logger.error(f"❌ Ollama HTTP {response.status_code}")
                
        except requests.exceptions.ConnectionError:
            logger.error(f"❌ Ollama non accessible à {OLLAMA_URL} — Assurez-vous qu'Ollama est lancé")
        except requests.exceptions.Timeout:
            logger.error(f"❌ Timeout Ollama à {OLLAMA_URL}")
        except Exception as e:
            logger.error(f"❌ Erreur vérification Ollama: {e}")

    def _pull_model(self):
        """Pull the Mistral model from Ollama."""
        try:
            logger.info(f"📥 Téléchargement du modèle {OLLAMA_MODEL}...")
            response = requests.post(
                f"{OLLAMA_URL}/api/pull",
                json={"name": OLLAMA_MODEL},
                timeout=600,  # 10 min timeout for download
            )
            
            if response.status_code == 200:
                logger.info(f"✅ Modèle {OLLAMA_MODEL} téléchargé avec succès")
                self.ollama_ready = True
            else:
                logger.error(f"❌ Erreur téléchargement: HTTP {response.status_code}")
        except Exception as e:
            logger.error(f"❌ Erreur lors du téléchargement du modèle: {e}")

    def _decode_base64_image(self, image_base64: str) -> str:
        """
        Decode base64 image data and save to temp file.
        Returns the path to the saved image.
        """
        try:
            # Create temp directory for images
            temp_dir = os.path.join(OVERLAYS_DIR, "temp")
            os.makedirs(temp_dir, exist_ok=True)
            
            # Generate filename
            temp_image_id = uuid.uuid4().hex[:8]
            temp_image_path = os.path.join(temp_dir, f"temp_image_{temp_image_id}.jpg")
            
            # Decode and save
            image_bytes = base64.b64decode(image_base64)
            with open(temp_image_path, "wb") as f:
                f.write(image_bytes)
            
            logger.info(f"✅ Base64 image decoded and saved to {temp_image_path}")
            return temp_image_path
        except Exception as e:
            logger.error(f"❌ Failed to decode base64 image: {e}")
            raise

    def _load_reports(self) -> Dict[str, Dict]:
        reports_file = os.path.join(REPORTS_DIR, "reports_index.json")
        if os.path.exists(reports_file):
            try:
                with open(reports_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error("❌ Load reports error: %s", e)
        return {}

    def _save_reports(self):
        reports_file = os.path.join(REPORTS_DIR, "reports_index.json")
        with open(reports_file, "w", encoding="utf-8") as f:
            json.dump(self.reports, f, indent=2, ensure_ascii=False)

    # ── LLM ──────────────────────────────────────────────────

    def _call_llm(self, prompt: str) -> str:
        # Re-check Ollama health before each call
        if not self.ollama_ready:
            self._check_ollama_health()
        
        if not self.ollama_ready:
            logger.error(f"❌ Ollama non prêt à {OLLAMA_URL}")
            return self._fallback_report_text()
        
        try:
            logger.info(f"📤 Appel Ollama à {OLLAMA_URL} avec modèle {OLLAMA_MODEL}")
            logger.info(f"⏳ Génération du rapport en cours (peut prendre 2-5 minutes)...")
            
            response = requests.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": OLLAMA_MODEL, 
                    "prompt": prompt, 
                    "stream": False,
                    "num_predict": 300,  # ⚡ Reduced tokens for faster generation
                    "temperature": 0.2,  # Lower = faster, more consistent
                    "top_p": 0.8,        # Nucleus sampling for efficiency
                },
                timeout=300,  # 5 minutes - Mistral on CPU is slow, need time to generate
            )
            logger.info(f"📥 Réponse Ollama Status: {response.status_code}")
            if response.status_code == 200:
                result = response.json().get("response", "").strip()
                if result:
                    logger.info(f"✅ LLM a généré {len(result)} caractères")
                    return result
                else:
                    logger.warning("⚠️ LLM a retourné une réponse vide")
                    return self._fallback_report_text()
            else:
                logger.error(f"❌ LLM HTTP Error {response.status_code}: {response.text[:200]}")
                return self._fallback_report_text()
        except requests.exceptions.Timeout:
            logger.error("❌ LLM timeout (5 minutes exceeded) - Mistral peut être surchargée ou trop lente")
            logger.error("💡 Solutions: 1) Redémarrer Ollama, 2) Réduire les appels simultanés, 3) Utiliser GPU")
            return self._fallback_report_text()
        except requests.exceptions.ConnectionError:
            logger.error("❌ LLM connexion refusée at %s", OLLAMA_URL)
            return self._fallback_report_text()
        except Exception as e:
            logger.error("❌ LLM error: %s", e)
            return self._fallback_report_text()
    def _fallback_report_text(self) -> str:
        return (
            "Service de génération de rapport temporairement indisponible. "
            "Veuillez consulter un médecin pour l'interprétation des résultats."
        )

    # ── Prompt builder ────────────────────────────────────────

    def _build_report_prompt(self, prediction: Dict,
                              patient_info: Dict = None) -> str:
        class_name  = prediction.get("class_name", "INCONNU")
        confidence  = prediction.get("confidence", 0.0)
        prob_normal = prediction.get("probabilities", {}).get("Normal", 0.0)
        prob_tumor  = prediction.get("probabilities", {}).get("Tumor", 0.0)
        timestamp   = prediction.get("timestamp", datetime.now().isoformat())

        patient_section = ""
        if patient_info:
            patient_section = f"""
INFORMATIONS PATIENT :
- Nom    : {patient_info.get('name', 'Non renseigné')}
- Âge    : {patient_info.get('age', 'Non renseigné')}
- Sexe   : {patient_info.get('gender', 'Non renseigné')}
- ID     : {patient_info.get('id', 'Non renseigné')}
"""

        return f"""
Tu es un médecin radiologue rédigeant un rapport d'analyse d'IRM cérébrale.
Rédige un rapport médical structuré et professionnel basé sur ces résultats.
{patient_section}
RÉSULTATS DE L'ANALYSE CNN :
- Classe prédite     : {class_name}
- Confiance          : {confidence:.2%}
- Probabilité Normal : {prob_normal:.2%}
- Probabilité Tumeur : {prob_tumor:.2%}
- Date d'analyse     : {timestamp}

STRUCTURE DU RAPPORT (respecte exactement cette structure) :

1. EN-TÊTE
   - Type d'examen : IRM cérébrale (analyse assistée par IA)
   - Date          : {datetime.now().strftime('%d/%m/%Y')}

2. RÉSULTAT PRINCIPAL
   - Résultat de l'analyse automatisée
   - Niveau de confiance du système

3. DESCRIPTION
   - Description détaillée des observations (2-3 phrases)
   - Zones d'intérêt détectées par le système

4. INTERPRÉTATION
   - Interprétation clinique préliminaire
   - Limitations de l'analyse automatisée

5. RECOMMANDATIONS
   - Actions recommandées selon le résultat
   - Urgence de la consultation médicale

6. AVERTISSEMENT LÉGAL
   - Rappel que ce rapport est généré automatiquement
   - Nécessité d'une validation par un médecin qualifié

LANGUE : Français médical professionnel
TON    : Objectif, précis, professionnel
"""

    # ── Generate from image (fully synchronous) ───────────────

    def generate_from_image(self, image_path: str,
                             patient_info: Dict = None,
                             save_overlay: bool = True) -> Dict:
        """
        Pipeline complet (fully synchronous — called via asyncio.to_thread).
        1. predict.py → prédiction CNN + Grad-CAM
        2. Mistral    → rédaction du rapport
        3. Sauvegarde du rapport + overlay
        """
        if not self.predictor:
            return {
                "success": False,
                "error":   "MRIPredictor non disponible. Vérifiez le modèle CNN.",
            }

        if not os.path.exists(image_path):
            return {"success": False, "error": f"Image non trouvée: {image_path}"}

        report_id    = uuid.uuid4().hex[:8]
        overlay_path = None

        if save_overlay:
            overlay_path = os.path.join(OVERLAYS_DIR, f"overlay_{report_id}.jpg")

        # 1. CNN prediction + Grad-CAM
        try:
            prediction = self.predictor.predict_with_gradcam(
                image_path,
                output_path=overlay_path,
                alpha=0.4,
            )
        except Exception as e:
            logger.error("❌ CNN prediction error: %s", e)
            return {"success": False, "error": f"Erreur CNN: {e}"}

        if not prediction.get("success"):
            return {"success": False, "error": prediction.get("error", "Erreur CNN")}

        # 2. Generate report via Mistral
        logger.info("🔹 Sending prompt to LLM...")
        prompt      = self._build_report_prompt(prediction, patient_info)
        report_text = self._call_llm(prompt)
        logger.info("🔹 LLM response received")

        # 3. Build and save report
        report = {
            "id":           report_id,
            "created_at":   datetime.now().isoformat(),
            "image_path":   image_path,
            "overlay_path": overlay_path,
            "patient_info": patient_info or {},
            "prediction": {
                "class_name":    prediction["class_name"],
                "confidence":    prediction["confidence"],
                "probabilities": prediction["probabilities"],
                "timestamp":     prediction["timestamp"],
            },
            "report_text":  report_text,
            "status":       "generated",
        }

        report_file = os.path.join(REPORTS_DIR, f"report_{report_id}.json")
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        self.reports[report_id] = {
            "id":         report_id,
            "file":       report_file,
            "created_at": report["created_at"],
        }
        self._save_reports()

        logger.info("✅ Rapport généré: %s (%s, %.1f%%)",
                    report_id, prediction["class_name"],
                    prediction["confidence"] * 100)

        return {"success": True, "report": report}

    # ── Generate from prediction (fully synchronous) ──────────

    def generate_from_prediction(self, prediction: Dict,
                                  patient_info: Dict = None) -> Dict:
        if not prediction:
            return {"success": False, "error": "Résultat CNN vide"}

        report_id = uuid.uuid4().hex[:8]

        logger.info("🔹 Sending prompt to LLM...")
        prompt      = self._build_report_prompt(prediction, patient_info)
        report_text = self._call_llm(prompt)
        logger.info("🔹 LLM response received")

        report = {
            "id":           report_id,
            "created_at":   datetime.now().isoformat(),
            "image_path":   prediction.get("image_path", ""),
            "overlay_path": prediction.get("overlay_saved"),
            "patient_info": patient_info or {},
            "prediction": {
                "class_name":    prediction.get("class_name", "INCONNU"),
                "confidence":    prediction.get("confidence", 0.0),
                "probabilities": prediction.get("probabilities", {}),
                "timestamp":     prediction.get("timestamp", datetime.now().isoformat()),
            },
            "report_text":  report_text,
            "status":       "generated",
        }

        report_file = os.path.join(REPORTS_DIR, f"report_{report_id}.json")
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        self.reports[report_id] = {
            "id":         report_id,
            "file":       report_file,
            "created_at": report["created_at"],
        }
        self._save_reports()

        logger.info("✅ Rapport depuis prédiction: %s", report_id)
        return {"success": True, "report": report}

    # ── Get report ────────────────────────────────────────────

    def get_report(self, report_id: str) -> Dict:
        if report_id not in self.reports:
            return {"success": False, "error": "Rapport non trouvé"}
        try:
            with open(self.reports[report_id]["file"], "r", encoding="utf-8") as f:
                return {"success": True, "report": json.load(f)}
        except Exception as e:
            return {"success": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# REQUEST HANDLER
# ══════════════════════════════════════════════════════════════

async def handle_request(agent: RapportAgent,
                          capability: str, data: Dict) -> Dict:
    try:
        if capability == "rapport.generate":
            # Handle base64 image data or file path
            image_path = data.get("image_path", "")
            image_base64 = data.get("image_base64", "")
            
            if image_base64:
                # Decode base64 image first
                try:
                    image_path = agent._decode_base64_image(image_base64)
                except Exception as e:
                    return {"success": False, "error": f"Failed to decode image: {str(e)}"}
            
            # Fully sync — run in thread to avoid blocking asyncio
            return await asyncio.to_thread(
                agent.generate_from_image,
                image_path,
                data.get("patient_info"),
                data.get("save_overlay", True),
            )

        if capability == "rapport.from_prediction":
            return await asyncio.to_thread(
                agent.generate_from_prediction,
                data.get("prediction", {}),
                data.get("patient_info"),
            )

        if capability == "rapport.get":
            return await asyncio.to_thread(
                agent.get_report,
                data.get("report_id", ""),
            )

        return {"success": False, "error": f"Capability inconnue: {capability}"}

    except Exception as e:
        logger.error("❌ Handler error [%s]: %s", capability, e)
        return {"success": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = RapportAgent()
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
                        "description":  "Agent de génération de rapports médicaux CNN + Grad-CAM",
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


# ══════════════════════════════════════════════════════════════
# ENTRY POINT
# ══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logger.info("👋 Agent stopped")