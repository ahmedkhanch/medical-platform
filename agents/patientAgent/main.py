"""
agents/patient_agent/main.py - Agent patient MCP
Gère toutes les opérations liées aux patients.
"""

import asyncio
import json
import logging
import uuid
import os
import sys
from datetime import datetime
from typing import Dict, Any

import websockets

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PatientProfileManager.patient_profile_manager import PatientProfileManager

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - PATIENT-AGENT - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class PatientAgent:

    def __init__(self, agent_id: str = None):
        self.agent_id        = agent_id or f"patient-agent-{uuid.uuid4().hex[:8]}"
        self.profile_manager = PatientProfileManager()
        self.websocket       = None
        self.connected       = False

        self.capabilities = [
            "patient.create",
            "patient.get",
            "patient.update",
            "patient.export",
            "patient.search",
            "patient.get_medical_history",
            "patient.add_allergy",
            "patient.remove_allergy",
            "patient.add_treatment",
            "patient.add_vaccination",
            "patient.vaccination_alerts",
            "patient.add_measure",
            "patient.add_disease",
            "patient.add_operation",
        ]

    # ══════════════════════════════════════════════════════
    # CONNEXION AU BUS MCP
    # ══════════════════════════════════════════════════════

    async def connect(self, bus_uri: str = None) -> bool:
        uri = bus_uri or os.getenv("MCP_BUS_URI", "ws://localhost:8765")
        try:
            self.websocket = await websockets.connect(uri)
            await self.websocket.send(json.dumps({
                'type': 'register',
                'service': {
                    'service_id':   self.agent_id,
                    'type':         'patient',
                    'capabilities': self.capabilities,
                    'metadata': {'version': '1.0.0', 'language': 'python'},
                },
            }))
            response = await self.websocket.recv()
            data     = json.loads(response)
            if data.get('type') == 'registered':
                self.connected = True
                logger.info(f"✅ Agent patient connecté : {self.agent_id}")
                logger.info(f"   URI       : {uri}")
                logger.info(f"   Capacités : {self.capabilities}")
                return True
            else:
                logger.error(f"❌ Enregistrement refusé : {data}")
                return False
        except Exception as e:
            logger.error(f"❌ Erreur connexion ({uri}) : {e}")
            return False

    # ══════════════════════════════════════════════════════
    # TRAITEMENT DES REQUÊTES
    # ══════════════════════════════════════════════════════

    async def handle_request(self, message: Dict) -> Dict[str, Any]:
        """
        Le bus MCP envoie :
        {
            "type": "request",
            "correlation_id": "...",
            "payload": {
                "capability": "patient.get",
                "data": { ... }
            }
        }
        capability et data sont donc dans message['payload'].
        """
        payload        = message.get('payload', {})
        capability     = payload.get('capability')
        data           = payload.get('data', {})
        correlation_id = message.get('correlation_id')

        logger.info(f"📨 Requête : {capability}  (corr: {correlation_id})")

        try:
            # ✅ Use user_id if patient_id not provided
            patient_id = data.get('patient_id') or data.get('user_id')
            
            if capability == 'patient.create':
                result = await asyncio.to_thread(
                    self.profile_manager.create_profile, **data
                )

            elif capability == 'patient.get':
                result = await asyncio.to_thread(
                    self.profile_manager.get_profile,
                    patient_id
                )

            elif capability == 'patient.update':
                result = await asyncio.to_thread(
                    self.profile_manager.update_profile,
                    patient_id,
                    data.get('updates', {})
                )

            elif capability == 'patient.export':
                result = await asyncio.to_thread(
                    self.profile_manager.get_profile,
                    patient_id
                )

            elif capability == 'patient.search':
                result = await asyncio.to_thread(
                    self.profile_manager.search_patients,
                    data.get('query', '')
                )

            elif capability == 'patient.get_medical_history':
                result = await asyncio.to_thread(
                    self.profile_manager.get_medical_summary,
                    patient_id
                )

            elif capability == 'patient.add_allergy':
                result = await asyncio.to_thread(
                    self.profile_manager.add_allergy,
                    patient_id,
                    data.get('allergy', {})
                )

            elif capability == 'patient.remove_allergy':
                result = await asyncio.to_thread(
                    self.profile_manager.remove_allergy,
                    patient_id,
                    data.get('allergy_id')
                )

            elif capability == 'patient.add_treatment':
                result = await asyncio.to_thread(
                    self.profile_manager.add_treatment,
                    patient_id,
                    data.get('treatment', {})
                )

            elif capability == 'patient.add_vaccination':
                result = await asyncio.to_thread(
                    self.profile_manager.add_vaccination,
                    patient_id,
                    data.get('vaccination', {})
                )

            elif capability == 'patient.vaccination_alerts':
                result = await asyncio.to_thread(
                    self.profile_manager.get_vaccination_alerts,
                    patient_id
                )

            elif capability == 'patient.add_measure':
                result = await asyncio.to_thread(
                    self.profile_manager.add_health_measure,
                    patient_id,
                    data.get('measure', {})
                )

            elif capability == 'patient.add_disease':
                result = await asyncio.to_thread(
                    self.profile_manager.add_chronic_disease,
                    patient_id,
                    data.get('disease', {})
                )

            elif capability == 'patient.add_operation':
                result = await asyncio.to_thread(
                    self.profile_manager.add_operation,
                    patient_id,
                    data.get('operation', {})
                )

            else:
                logger.warning(f"⚠️ Capacité non supportée : {capability}")
                return {
                    'success': False,
                    'error':   f"Capacité '{capability}' non supportée",
                }

            return {'success': True, 'data': result}

        except TypeError as e:
            logger.error(f"❌ Paramètres invalides pour {capability} : {e}")
            return {'success': False, 'error': f"Paramètres invalides : {e}"}
        except Exception as e:
            logger.error(f"❌ Erreur traitement {capability} : {e}")
            return {'success': False, 'error': str(e)}

    # ══════════════════════════════════════════════════════
    # BOUCLE PRINCIPALE
    # ══════════════════════════════════════════════════════

    async def run(self):
        try:
            async for message in self.websocket:
                try:
                    data = json.loads(message)
                except json.JSONDecodeError as e:
                    logger.error(f"❌ Message JSON invalide : {e}")
                    continue

                msg_type = data.get('type')

                if msg_type == 'request':
                    response = await self.handle_request(data)
                    await self.websocket.send(json.dumps({
                        'type':           'response',
                        'correlation_id': data.get('correlation_id'),
                        'payload':        response,
                    }))
                elif msg_type == 'ping':
                    await self.websocket.send(json.dumps({'type': 'pong'}))
                elif msg_type == 'shutdown':
                    logger.info("🛑 Arrêt demandé par le bus")
                    break
                else:
                    logger.debug(f"Message ignoré (type: {msg_type})")

        except asyncio.CancelledError:
            logger.info("⏹️ Tâche annulée")
            self.connected = False
            raise
        except websockets.exceptions.ConnectionClosed as e:
            logger.warning(f"⚠️ Connexion au bus fermée : {e}")
            self.connected = False
        except Exception as e:
            logger.error(f"❌ Erreur dans la boucle run : {e}")
            self.connected = False

    async def start(self, bus_uri: str = None):
        retry_delay = 5
        while True:
            try:
                if not self.connected:
                    success = await self.connect(bus_uri)
                    if not success:
                        logger.warning(f"⏳ Reconnexion dans {retry_delay}s...")
                        await asyncio.sleep(retry_delay)
                        retry_delay = min(retry_delay * 2, 60)
                        continue
                retry_delay = 5
                await self.run()
            except asyncio.CancelledError:
                logger.info("⏹️ Arrêt du service")
                self.connected = False
                break
            except KeyboardInterrupt:
                logger.info("✋ Arrêt par utilisateur")
                self.connected = False
                break
            except Exception as e:
                logger.error(f"❌ Erreur critique : {e}")
            self.connected = False
            logger.warning(f"⏳ Reconnexion dans {retry_delay}s...")
            try:
                await asyncio.sleep(retry_delay)
            except (asyncio.CancelledError, KeyboardInterrupt):
                logger.info("✋ Arrêt pendu")
                break
            retry_delay = min(retry_delay * 2, 60)


async def main():
    agent = PatientAgent()
    try:
        await agent.start()
    except KeyboardInterrupt:
        logger.info("👋 Agent stopped")
    except asyncio.CancelledError:
        logger.info("👋 Agent stopped")
    finally:
        # Ensure websocket is properly closed
        if agent.websocket:
            try:
                await agent.websocket.close()
            except Exception as e:
                logger.debug(f"Erreur fermeture websocket : {e}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("👋 Agent stopped")
    except Exception as e:
        logger.error(f"❌ Erreur fatale : {e}")