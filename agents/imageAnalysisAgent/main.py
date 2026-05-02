"""
agents/imageAnalysisAgent/main.py
Specialized agent for medical image analysis (IRM scans).
Routes to rapport_agent for CNN + report generation.
Connected to MCP bus via WebSocket.

Capabilities:
  - image.analyze — Analyze IRM image and return medical report with uncertainty
"""

import asyncio
import base64
import json
import logging
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Dict, Optional

import websockets

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("image_analysis_agent")

# Configuration
BUS_URL    = os.getenv("MCP_BUS_URL", "ws://localhost:8765")
SERVICE_ID = "image_analysis_agent"
CAPABILITIES = [
    "image.analyze",  # Analyze medical image and return report with uncertainty
]


# ══════════════════════════════════════════════════════════════
# IMAGE ANALYSIS AGENT
# ══════════════════════════════════════════════════════════════

class ImageAnalysisAgent:
    def __init__(self):
        self.mcp_client = None
        logger.info("✅ ImageAnalysisAgent initialized")
    
    def _resolve_image_path(self, image_path: str) -> str:
        """
        Convert URL or relative path to absolute file path.
        Examples:
        - /uploads/chat/{uuid}.jpg → ./uploads/chat/{uuid}.jpg → /absolute/path/uploads/chat/{uuid}.jpg
        - ./data/images/scan.jpg → /absolute/path/data/images/scan.jpg
        - /absolute/path → /absolute/path (no change)
        """
        # Step 1: Remove leading slash if it's a URL-style path
        if image_path.startswith("/uploads/"):
            image_path = image_path.lstrip("/")  # /uploads/chat/x.jpg → uploads/chat/x.jpg
        
        # Step 2: Make absolute if relative
        if not os.path.isabs(image_path):
            image_path = os.path.abspath(image_path)
        
        logger.info("📍 Resolved image path: %s", image_path)
        return image_path
    
    async def handle(self, capability: str, data: Dict) -> Dict:
        """Route capability requests."""
        if capability == "image.analyze":
            return await self._handle_analyze_image(data)
        
        return {"success": False, "error": f"Capability unknown: {capability}"}
    
    async def _handle_analyze_image(self, data: Dict) -> Dict:
        """
        Analyze medical IRM image and generate report.
        Routes to rapport.generate capability via MCP bus.
        
        Input:
        - image_path: Path to IRM image file (PNG/JPG)
        - image_base64: OR Base64-encoded image data
        - language: Optional language (en/fr/ar/tn) — defaults to fr
        
        Returns:
        - success: bool
        - report: Medical report with uncertainty disclaimer
        - analysis: {class, confidence, confidence_percent}
        - uncertainty_disclaimer: Multi-language warning
        - recommendation: Doctor consultation recommendation
        """
        start_time = datetime.now()
        
        # Get image (either from path or base64)
        image_path = data.get("image_path")
        image_base64 = data.get("image_base64")
        language = data.get("language", "fr")  # Default to French
        
        if not image_path and not image_base64:
            return {
                "success": False,
                "error": "Image required: provide either 'image_path' or 'image_base64'"
            }
        
        # If base64 provided, decode and save temporarily
        if image_base64 and not image_path:
            try:
                # Create temp directory
                temp_dir = "./data/temp_images"
                os.makedirs(temp_dir, exist_ok=True)
                
                # Decode and save
                image_bytes = base64.b64decode(image_base64)
                image_id = uuid.uuid4().hex[:8]
                image_path = os.path.join(temp_dir, f"image_{image_id}.jpg")
                
                with open(image_path, "wb") as f:
                    f.write(image_bytes)
                
                logger.info("✅ Base64 image decoded and saved to %s", image_path)
            except Exception as e:
                logger.error("❌ Failed to decode base64 image: %s", e)
                return {"success": False, "error": f"Image decoding failed: {e}"}
        
        # Convert URL-style paths to absolute file paths
        if image_path:
            image_path = self._resolve_image_path(image_path)
        
        # Verify image exists
        if not os.path.exists(image_path):
            return {
                "success": False,
                "error": f"Image not found: {image_path}"
            }
        
        # Route to rapport agent via MCP bus
        try:
            logger.info("📤 Sending image to rapport.generate (CNN + report generation)...")
            
            # We'll import and call MCP client here
            # This gets populated when WebSocket connects
            if not hasattr(self, '_mcp_request'):
                return {
                    "success": False,
                    "error": "MCP bus not yet connected"
                }
            
            # Call rapport.generate capability
            rapport_result = await self._mcp_request(
                capability="rapport.generate",
                data={"image_path": image_path},
                timeout=300  # 5 minutes for CNN + LLM generation
            )
            
            logger.info("✅ Rapport received — %.1fs", (datetime.now() - start_time).total_seconds())
            
            if not rapport_result.get("success"):
                return {
                    "success": False,
                    "error": rapport_result.get("error", "Report generation failed")
                }
            
            # Extract report data
            report = rapport_result.get("report", {})
            prediction = report.get("prediction", {})
            report_text = report.get("report_text", "")
            
            confidence = prediction.get("confidence", 0.0)
            class_name = prediction.get("class_name", "Unknown")
            
            # Format response based on language
            uncertainty_disclaimers = {
                "en": f"⚠️ This analysis is AI-assisted with {confidence*100:.1f}% confidence. It is not a medical diagnosis. A qualified doctor must validate these findings.",
                "fr": f"⚠️ Cette analyse est assistée par IA avec une confiance de {confidence*100:.1f}%. Ce n'est pas un diagnostic médical. Un médecin qualifié doit valider ces résultats.",
                "ar": f"⚠️ هذا التحليل يعتمد على الذكاء الاصطناعي بدرجة ثقة {confidence*100:.1f}%. إنه ليس تشخيصًا طبيًا. يجب على طبيب مؤهل التحقق من هذه النتائج.",
                "tn": f"⚠️ هذا التحليل مع ذكاء اصطناعي بنسبة {confidence*100:.1f}%. ما هو تشخيص طبي. باش يلزم طبيب معايين يتحقق."
            }
            
            recommendation_text = {
                "en": "👨‍⚕️ RECOMMENDATION: Consult a medical specialist (radiologist or neurologist) for professional interpretation.",
                "fr": "👨‍⚕️ RECOMMANDATION: Consultez un médecin spécialiste (radiologue ou neurologue) pour une interprétation professionnelle.",
                "ar": "👨‍⚕️ التوصية: استشر متخصصًا طبيًا (أخصائي الأشعات أو طبيب الأعصاب) للحصول على تفسير احترافي.",
                "tn": "👨‍⚕️ التوصية: راجع طبيب متخصص (أخصائي الأشعات أو طبيب الأعصاب) باش يقول لك الكلمة الأخيرة."
            }
            
            lang_key = language if language in ["en", "fr", "ar", "tn"] else "fr"
            
            # Build final response
            final_response = f"""{report_text}

{uncertainty_disclaimers.get(lang_key, uncertainty_disclaimers["fr"])}

{recommendation_text.get(lang_key, recommendation_text["fr"])}
"""
            
            return {
                "success": True,
                "report": final_response,
                "analysis": {
                    "class": class_name,
                    "confidence": confidence,
                    "confidence_percent": f"{confidence*100:.1f}%"
                },
                "uncertainty_disclaimer": uncertainty_disclaimers.get(lang_key),
                "recommendation": recommendation_text.get(lang_key),
                "language": lang_key,
                "mode": "image_analysis_agent",
                "processing_time_seconds": (datetime.now() - start_time).total_seconds()
            }
            
        except Exception as e:
            logger.error("❌ Image analysis failed: %s", e)
            return {
                "success": False,
                "error": f"Image analysis failed: {e}"
            }


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = ImageAnalysisAgent()
    
    logger.info("🔌 Connecting to MCP bus at %s", BUS_URL)
    
    while True:
        try:
            async with websockets.connect(BUS_URL) as ws:
                # Store MCP request function for use in handler
                async def mcp_request(capability: str, data: Dict, timeout: int = 30) -> Dict:
                    """Make request to another agent via MCP bus."""
                    correlation_id = uuid.uuid4().hex[:8]
                    
                    # Send request
                    await ws.send(json.dumps({
                        "type": "request",
                        "correlation_id": correlation_id,
                        "payload": {
                            "capability": capability,
                            "data": data,
                        }
                    }))
                    
                    # Wait for response
                    start_time = datetime.now()
                    while True:
                        response = await asyncio.wait_for(ws.recv(), timeout=timeout)
                        msg = json.loads(response)
                        
                        if msg.get("correlation_id") == correlation_id:
                            return msg.get("payload", {})
                        
                        if (datetime.now() - start_time).total_seconds() > timeout:
                            raise TimeoutError(f"MCP request timeout ({timeout}s)")
                
                agent._mcp_request = mcp_request
                
                # Register on bus
                await ws.send(json.dumps({
                    "type": "register",
                    "service": {
                        "service_id":   SERVICE_ID,
                        "type":         "agent",
                        "capabilities": CAPABILITIES,
                        "description":  "Specialized agent for medical image analysis (IRM scans)",
                    }
                }))
                logger.info("✅ Registered on bus as '%s'", SERVICE_ID)
                
                # Listen for requests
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
                        payload = msg.get("payload", {})
                        capability = payload.get("capability", "")
                        data = payload.get("data", {})
                        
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
                            # Send response
                            response_msg = {
                                "type": "response",
                                "correlation_id": correlation_id,
                                "payload": result,
                            }
                            await ws.send(json.dumps(response_msg))
                            logger.info("  ✓ Response sent (corr_id: %s)", correlation_id)
                            await asyncio.sleep(0.1)
                        except Exception as e:
                            logger.error("❌ Failed to send response: %s", e)
                            break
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
