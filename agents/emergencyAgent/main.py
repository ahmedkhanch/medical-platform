"""
agents/emergencyAgent/main.py
Agent d'urgence médicale — connecté au bus MCP via WebSocket.

Capabilities :
  - emergency.trigger
  - emergency.get_contacts
  - emergency.nearest_hospital
"""

import asyncio
import json
import logging
import os
import uuid
from datetime import datetime
from typing import Dict, List, Optional

import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("emergency_agent")

BUS_URL      = os.getenv("MCP_BUS_URL", "ws://localhost:8765")
SERVICE_ID   = "emergency_agent"
CAPABILITIES = [
    "emergency.trigger",
    "emergency.get_contacts",
    "emergency.nearest_hospital",
]

# Numéros d'urgence Tunisie
EMERGENCY_CONTACTS = [
    {"name": "SAMU",             "number": "190", "type": "medical"},
    {"name": "Pompiers",         "number": "198", "type": "fire"},
    {"name": "Police",           "number": "197", "type": "police"},
    {"name": "Garde nationale",  "number": "193", "type": "security"},
]

# Hôpitaux Sfax avec coordonnées
HOSPITALS_SFAX = [
    {
        "id":      "hop1",
        "name":    "CHU Hédi Chaker",
        "address": "Route El Ain, Sfax",
        "phone":   "+216 74 241 833",
        "lat":     34.7406,
        "lng":     10.7621,
        "has_emergency": True,
    },
    {
        "id":      "hop2",
        "name":    "Hôpital Habib Bourguiba",
        "address": "Avenue Habib Bourguiba, Sfax",
        "phone":   "+216 74 296 100",
        "lat":     34.7480,
        "lng":     10.7600,
        "has_emergency": True,
    },
]

ALERTS_FILE = "data/emergency_alerts.json"


# ══════════════════════════════════════════════════════════════
# EMERGENCY AGENT
# ══════════════════════════════════════════════════════════════

class EmergencyAgent:
    def __init__(self):
        os.makedirs("data", exist_ok=True)
        self.alerts: List[Dict] = self._load_alerts()
        logger.info("✅ Emergency agent initialisé")

    def _load_alerts(self) -> List[Dict]:
        if os.path.exists(ALERTS_FILE):
            try:
                with open(ALERTS_FILE, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return []

    def _save_alerts(self):
        with open(ALERTS_FILE, "w", encoding="utf-8") as f:
            json.dump(self.alerts, f, indent=2, ensure_ascii=False)

    def trigger_alert(self, user_id: str, message: str,
                       location: Dict = None) -> Dict:
        alert = {
            "id":         uuid.uuid4().hex[:8],
            "user_id":    user_id,
            "message":    message,
            "location":   location,
            "timestamp":  datetime.now().isoformat(),
            "status":     "active",
        }
        self.alerts.append(alert)
        self._save_alerts()
        logger.info("🚨 Emergency alert triggered: %s", alert["id"])
        return {
            "success":  True,
            "alert_id": alert["id"],
            "message":  "Alerte enregistrée. Appelez le 190 immédiatement.",
            "contacts": EMERGENCY_CONTACTS,
        }

    def get_emergency_contacts(self) -> Dict:
        return {"success": True, "contacts": EMERGENCY_CONTACTS}

    def get_nearest_hospital(self, latitude: float = None,
                              longitude: float = None) -> Dict:
        if not latitude or not longitude:
            return {"success": True, "hospitals": HOSPITALS_SFAX}

        import math
        def dist(h):
            dlat = math.radians(h["lat"] - latitude)
            dlng = math.radians(h["lng"] - longitude)
            a = (math.sin(dlat/2)**2 +
                 math.cos(math.radians(latitude)) *
                 math.cos(math.radians(h["lat"])) *
                 math.sin(dlng/2)**2)
            return 6371 * 2 * math.atan2(math.sqrt(a), math.sqrt(1-a))

        hospitals = sorted(HOSPITALS_SFAX, key=dist)
        return {
            "success":   True,
            "hospitals": hospitals,
            "nearest":   hospitals[0] if hospitals else None,
        }


# ══════════════════════════════════════════════════════════════
# REQUEST HANDLER
# ══════════════════════════════════════════════════════════════

async def handle_request(agent: EmergencyAgent,
                          capability: str, data: Dict) -> Dict:
    try:
        if capability == "emergency.trigger":
            return agent.trigger_alert(
                user_id  = data.get("user_id", "anonymous"),
                message  = data.get("message", ""),
                location = data.get("location"),
            )

        if capability == "emergency.get_contacts":
            return agent.get_emergency_contacts()

        if capability == "emergency.nearest_hospital":
            return agent.get_nearest_hospital(
                latitude  = data.get("latitude"),
                longitude = data.get("longitude"),
            )

        return {"success": False, "error": f"Capability inconnue: {capability}"}

    except Exception as e:
        logger.error("❌ Handler error [%s]: %s", capability, e)
        return {"success": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = EmergencyAgent()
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
                        "description":  "Agent d'urgence médicale — Sfax",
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