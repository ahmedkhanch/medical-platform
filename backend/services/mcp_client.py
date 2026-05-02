"""
backend/services/mcp_client.py
Client MCP asynchrone — communication avec le bus MCP via WebSocket.
"""

import asyncio
import json
import logging
import os
import uuid
from typing import Dict, Any, Optional

import websockets

logger = logging.getLogger(__name__)


class MCPClient:
    def __init__(self, uri: str = None):
        self.uri        = uri or os.getenv("MCP_BUS_URI", "ws://localhost:8765")
        self.websocket: Optional[websockets.WebSocketClientProtocol] = None
        self.connected  = False
        self.service_id = f"backend-{uuid.uuid4().hex[:8]}"
        self.pending_requests: Dict[str, asyncio.Future] = {}
        self.receive_task: Optional[asyncio.Task] = None

    async def connect(self) -> bool:
        try:
            self.websocket = await websockets.connect(self.uri)
            await self.websocket.send(json.dumps({
                "type": "register",
                "service": {
                    "service_id":   self.service_id,
                    "type":         "backend",
                    "capabilities": ["gateway"],
                },
            }))
            response = await self.websocket.recv()
            data     = json.loads(response)
            if data.get("type") == "registered":
                self.connected    = True
                self.receive_task = asyncio.create_task(self._receive_loop())
                logger.info("✅ MCP connecté : %s @ %s", self.service_id, self.uri)
                return True
            logger.error("❌ Enregistrement MCP refusé : %s", data)
            return False
        except websockets.exceptions.WebSocketException as e:
            logger.error("❌ WebSocket MCP (%s) : %s", self.uri, e)
            return False
        except Exception as e:
            logger.error("❌ Connexion MCP : %s", e)
            return False

    async def _receive_loop(self):
        try:
            async for raw in self.websocket:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError as e:
                    logger.error("❌ JSON invalide : %s", e)
                    continue

                msg_type = data.get("type")

                if msg_type == "response":
                    corr_id = data.get("correlation_id")
                    future  = self.pending_requests.pop(corr_id, None)
                    if future and not future.done():
                        logger.info("📥 Response received (corr=%s) — sending result", corr_id)
                        future.set_result(data.get("payload", {}))
                    elif not future:
                        logger.warning("⚠️ Réponse orpheline (corr=%s) — request timed out before response arrived", corr_id)
                    else:
                        logger.warning("⚠️ Response for completed future (corr=%s)", corr_id)
                elif msg_type == "pong":
                    pass
                else:
                    logger.debug("Message ignoré (type=%s)", msg_type)

        except websockets.exceptions.ConnectionClosed as e:
            logger.warning("⚠️ MCP connection closed (%s) — %d pending requests will fail", e, len(self.pending_requests))
            self.connected = False
            self._cancel_pending(f"Connexion fermée: {e}")
        except asyncio.CancelledError:
            logger.info("🛑 Receive loop cancelled")
            pass
        except Exception as e:
            logger.error("❌ Boucle réception : %s", e)
            self.connected = False
            self._cancel_pending(str(e))

    def _cancel_pending(self, reason: str = "MCP déconnecté"):
        for corr_id, future in list(self.pending_requests.items()):
            if not future.done():
                future.set_exception(Exception(f"MCP annulé : {reason}"))
        self.pending_requests.clear()

    async def request(self,
                      capability: str,
                      data:       Dict[str, Any],
                      timeout:    int = 60) -> Dict:
        if not self.connected:
            logger.warning("⚠️ MCP déconnecté — reconnexion…")
            if not await self.connect():
                raise Exception("Impossible de se connecter au bus MCP")

        correlation_id = uuid.uuid4().hex[:8]
        loop           = asyncio.get_event_loop()
        future         = loop.create_future()
        self.pending_requests[correlation_id] = future

        try:
            logger.info("📤 Sending request (corr=%s, capability=%s, timeout=%ds)", correlation_id, capability, timeout)
            await self.websocket.send(json.dumps({
                "type":           "request",
                "from":           self.service_id,
                "correlation_id": correlation_id,
                "payload": {
                    "capability": capability,
                    "data":       data,
                },
            }))
            logger.info("⏳ Waiting for response (corr=%s)…", correlation_id)
            result = await asyncio.wait_for(future, timeout=timeout)
            logger.info("✅ Got response (corr=%s)", correlation_id)
            return result

        except asyncio.TimeoutError:
            self.pending_requests.pop(correlation_id, None)
            logger.error("❌ Timeout %ds sur '%s' (corr=%s)", timeout, capability, correlation_id)
            raise Exception(f"Timeout ({timeout}s) sur '{capability}'")
        except Exception:
            self.pending_requests.pop(correlation_id, None)
            raise
        except Exception:
            self.pending_requests.pop(correlation_id, None)
            raise

    async def close(self):
        self._cancel_pending("Backend arrêté")
        if self.receive_task and not self.receive_task.done():
            self.receive_task.cancel()
            try:
                await self.receive_task
            except asyncio.CancelledError:
                pass
        if self.websocket:
            await self.websocket.close()
        self.connected = False
        logger.info("👋 MCP client fermé")


mcp_client = MCPClient()