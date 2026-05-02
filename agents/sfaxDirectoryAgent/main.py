"""
agents/sfaxDirectoryAgent/main.py
Annuaire médical Sfax — connecté au bus MCP via WebSocket.
"""

import asyncio
import json
import logging
import os
import uuid
import math
import datetime
from typing import Dict, List, Optional, Any
from dataclasses import dataclass
from enum import Enum

import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("directory_agent")

BUS_URL      = os.getenv("MCP_BUS_URL", "ws://localhost:8765")
SERVICE_ID   = "directory_agent"
CAPABILITIES = [
    "directory.search",
    "directory.get_professional",
    "directory.nearby",
    "directory.pharmacies_garde",
    "directory.export_map",
    "directory.get_facility",
    "directory.refresh",
    "doctor.update_profile",
    "doctor.get_hours",
    "doctor.update_hours",
]

DATA_DIR = "data/directory"


class PharmacyType(Enum):
    REGULAR = "regular"
    DUTY    = "duty"


@dataclass
class Coordinates:
    lat: float
    lng: float

    def distance_to(self, other: "Coordinates") -> float:
        R  = 6371.0
        φ1 = math.radians(self.lat)
        φ2 = math.radians(other.lat)
        Δφ = math.radians(other.lat - self.lat)
        Δλ = math.radians(other.lng - self.lng)
        a  = math.sin(Δφ/2)**2 + math.cos(φ1)*math.cos(φ2)*math.sin(Δλ/2)**2
        return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


class SfaxDirectoryAgent:
    def __init__(self, data_dir: str = DATA_DIR):
        self.data_dir = data_dir
        os.makedirs(data_dir, exist_ok=True)

        self.professionals: Dict[str, Dict] = self._load("professionals.json")
        self.facilities:    Dict[str, Dict] = self._load("facilities.json")
        self.pharmacies:    Dict[str, Dict] = self._load("pharmacies.json")

        logger.info("✅ Annuaire Sfax initialisé — %d professionnels, %d établissements, %d pharmacies",
                    len(self.professionals), len(self.facilities), len(self.pharmacies))

    def _load(self, filename: str) -> Dict[str, Dict]:
        path = os.path.join(self.data_dir, filename)
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    return {item["id"]: item for item in raw if "id" in item}
                return raw
            except Exception as e:
                logger.error("❌ Load error %s: %s", filename, e)
        return {}

    def _save_data(self):
        for name, data in [
            ("professionals.json", self.professionals),
            ("facilities.json",    self.facilities),
            ("pharmacies.json",    self.pharmacies),
        ]:
            path = os.path.join(self.data_dir, name)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(list(data.values()), f, indent=2, ensure_ascii=False)

    # ── Directory methods ─────────────────────────────────────

    def search_professionals(self, query: str = "", specialty: str = None,
                              location: Coordinates = None,
                              radius_km: float = 5.0) -> List[Dict]:
        results = []
        q = query.lower()
        
        # ✅ Extract specialty from query if not explicitly provided
        # Handle variations: "cardiologue", "cardiologist", "cardiology", etc.
        if not specialty and q:
            specialty_keywords = {
                "cardiolog": "Cardiologist",
                "neurolog": "Neurologist", 
                "dermatolog": "Dermatologist",
                "ophtalmolog": "Ophthalmologist",
                "pediatr": "Pediatrician",
                "psychiatr": "Psychiatrist",
                "gynecolog": "Gynecologist",
                "urog": "Urologist",
                "orthoped": "Orthopedist",
            }
            for key, spec in specialty_keywords.items():
                if key in q:
                    specialty = spec
                    break

        # Search in-memory professionals from JSON
        for prof in self.professionals.values():
            # If specialty filter, check specialty
            if specialty and prof.get("specialty", "").lower() != specialty.lower():
                continue
            # Also check name/description with remaining query
            if q and q not in prof.get("name", "").lower() and q not in prof.get("description", "").lower():
                continue
            if location:
                coords = prof.get("address", {})
                if coords and coords.get("coordinates"):
                    c    = coords["coordinates"]
                    dist = location.distance_to(Coordinates(lat=c["lat"], lng=c["lng"]))
                    if dist > radius_km:
                        continue
                    prof = {**prof, "distance_km": round(dist, 2)}
            results.append(prof)
        
        # ✅ Also search database for newly registered doctors
        try:
            import sqlite3
            db_path = "data/databases/medical.db"
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            params_requests = []
            
            # Build WHERE clause - simple specialty filter if extracted
            where_requests = " WHERE status IN ('pending', 'approved')"
            if specialty:
                where_requests += " AND specialty LIKE ?"
                params_requests.append(f"%{specialty}%")
            
            # Simple query - search in doctor_requests table which has specialty
            search_query = f'''
                SELECT id, first_name, last_name, email, phone, NULL as avatar,
                       specialty, license_number, clinic_address, description, 
                       CASE WHEN status = 'approved' THEN 'approved' ELSE 'pending' END as source
                FROM doctor_requests
                {where_requests}
            '''
            
            cursor.execute(search_query, params_requests)
            db_rows = cursor.fetchall()
            conn.close()
            
            # Add database results that aren't already in results (avoid duplicates)
            result_ids = {r.get('id') for r in results}
            for row in db_rows:
                if row['id'] not in result_ids:
                    prof = {
                        'id': row['id'],
                        'professional_id': row['id'],
                        'name': f"{row['first_name']} {row['last_name']}",
                        'first_name': row['first_name'],
                        'last_name': row['last_name'],
                        'email': row['email'],
                        'phone': row['phone'],
                        'specialty': row['specialty'],
                        'license_number': row['license_number'],
                        'clinic_address': row['clinic_address'],
                        'description': row['description'],
                        'avatar': row['avatar'],
                        'status': 'approved' if row['source'] == 'approved' else 'pending',
                    }
                    results.append(prof)
        except Exception as e:
            logger.error(f"❌ Error searching database: {e}")
        
        if location:
            results.sort(key=lambda x: x.get("distance_km", 999))
        return results

    def get_professional_details(self, professional_id: str) -> Optional[Dict]:
        """Get professional from cache or database"""
        # First search in-memory cache
        prof = self.professionals.get(professional_id)
        if not prof:
            # Search by user_id in cache
            for p in self.professionals.values():
                if p.get("user_id") == professional_id:
                    prof = p
                    break
        
        # If not found in cache, query database for newly registered doctors
        if not prof:
            try:
                import sqlite3
                db_path = "data/databases/medical.db"
                conn = sqlite3.connect(db_path)
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                
                # Search in both users (approved doctors) and doctor_requests
                cursor.execute('''
                    SELECT * FROM users
                    WHERE (id = ? OR email = ?) AND role = 'doctor'
                    LIMIT 1
                ''', (professional_id, professional_id))
                
                row = cursor.fetchone()
                if row:
                    # Found in users table (approved doctor)
                    prof = {
                        'id': row['id'],
                        'professional_id': row['id'],
                        'first_name': row['first_name'],
                        'last_name': row['last_name'],
                        'email': row['email'],
                        'phone': row['phone'],
                        'avatar': row['avatar'],
                        'specialty': '',
                        'license_number': '',
                        'clinic_address': '',
                        'description': '',
                        'working_hours': [],
                    }
                    
                    # Get additional info from doctor_requests
                    cursor.execute('''
                        SELECT specialty, license_number, clinic_address, description, extra_data
                        FROM doctor_requests
                        WHERE user_id = ? OR email = ?
                        ORDER BY created_at DESC LIMIT 1
                    ''', (professional_id, row['email']))
                    
                    req = cursor.fetchone()
                    if req:
                        prof['specialty'] = req['specialty']
                        prof['license_number'] = req['license_number']
                        prof['clinic_address'] = req['clinic_address']
                        prof['description'] = req['description']
                        if req['extra_data']:
                            try:
                                extra = json.loads(req['extra_data'])
                                prof['working_hours'] = extra.get('working_hours', [])
                            except:
                                pass
                else:
                    # Check doctor_requests for pending registrations
                    cursor.execute('''
                        SELECT * FROM doctor_requests
                        WHERE id = ? OR email = ?
                        LIMIT 1
                    ''', (professional_id, professional_id))
                    
                    req = cursor.fetchone()
                    if req:
                        extra = {}
                        if req['extra_data']:
                            try:
                                extra = json.loads(req['extra_data'])
                            except:
                                pass
                        
                        prof = {
                            'id': req['id'],
                            'professional_id': req['id'],
                            'first_name': req['first_name'],
                            'last_name': req['last_name'],
                            'email': req['email'],
                            'phone': req['phone'],
                            'specialty': req['specialty'],
                            'license_number': req['license_number'],
                            'clinic_address': req['clinic_address'],
                            'description': req['description'],
                            'avatar': extra.get('avatar'),
                            'working_hours': extra.get('working_hours', []),
                            'status': req['status'],
                        }
                        logger.info(f"✅ Found pending doctor {professional_id} from database")
                
                conn.close()
            except Exception as e:
                logger.error(f"❌ Error querying database for professional: {e}")
        
        if not prof:
            return None
        
        facility = None
        if prof.get("facility_id"):
            facility = self.facilities.get(prof["facility_id"])
        return {**prof, "facility": facility}

    def get_duty_pharmacies(self, date: str = None,
                             location: Coordinates = None,
                             radius_km: float = 10.0) -> List[Dict]:
        date    = date or datetime.datetime.now().strftime("%Y-%m-%d")
        results = []

        for pharm in self.pharmacies.values():
            on_duty = (date in pharm.get("duty_dates", []) or
                       pharm.get("pharmacy_type") == PharmacyType.DUTY.value)
            if not on_duty:
                continue
            if location:
                coords = pharm.get("address", {})
                if coords and coords.get("coordinates"):
                    c    = coords["coordinates"]
                    dist = location.distance_to(Coordinates(lat=c["lat"], lng=c["lng"]))
                    if dist > radius_km:
                        continue
                    pharm = {**pharm, "distance_km": round(dist, 2)}
            results.append(pharm)

        results.sort(key=lambda x: x.get("distance_km", 999))
        return results

    def get_nearby_healthcare(self, latitude: float, longitude: float,
                               radius_km: float = 5.0,
                               types: List[str] = None) -> Dict:
        location = Coordinates(lat=latitude, lng=longitude)
        result   = {"professionals": [], "facilities": [], "pharmacies": []}

        if not types or "professional" in types:
            result["professionals"] = self.search_professionals(
                location=location, radius_km=radius_km
            )
        if not types or "facility" in types:
            for fac in self.facilities.values():
                coords = fac.get("address", {})
                if coords and coords.get("coordinates"):
                    c    = coords["coordinates"]
                    dist = location.distance_to(Coordinates(lat=c["lat"], lng=c["lng"]))
                    if dist <= radius_km:
                        result["facilities"].append({**fac, "distance_km": round(dist, 2)})
        if not types or "pharmacy" in types:
            for pharm in self.pharmacies.values():
                coords = pharm.get("address", {})
                if coords and coords.get("coordinates"):
                    c    = coords["coordinates"]
                    dist = location.distance_to(Coordinates(lat=c["lat"], lng=c["lng"]))
                    if dist <= radius_km:
                        result["pharmacies"].append({**pharm, "distance_km": round(dist, 2)})

        for cat in result:
            result[cat].sort(key=lambda x: x.get("distance_km", 999))

        return result

    def get_facility_details(self, facility_id: str) -> Optional[Dict]:
        facility = self.facilities.get(facility_id)
        if not facility:
            return None
        professionals = [
            p for p in self.professionals.values()
            if p.get("facility_id") == facility_id
        ]
        return {**facility, "professionals": professionals}

    def export_for_map(self) -> Dict:
        features = []
        for prof in self.professionals.values():
            coords = prof.get("address", {})
            if coords and coords.get("coordinates"):
                c = coords["coordinates"]
                features.append({
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [c["lng"], c["lat"]]},
                    "properties": {
                        "id": prof["id"], "type": "professional",
                        "name": prof["name"], "specialty": prof.get("specialty"),
                        "phone": prof.get("phone"),
                    },
                })
        for fac in self.facilities.values():
            coords = fac.get("address", {})
            if coords and coords.get("coordinates"):
                c = coords["coordinates"]
                features.append({
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [c["lng"], c["lat"]]},
                    "properties": {
                        "id": fac["id"], "type": "facility",
                        "name": fac["name"],
                        "has_emergency": fac.get("has_emergency", False),
                    },
                })
        return {"type": "FeatureCollection", "features": features}

    def get_stats(self) -> Dict:
        return {
            "total_professionals": len(self.professionals),
            "total_facilities":    len(self.facilities),
            "total_pharmacies":    len(self.pharmacies),
        }

    def refresh_from_sources(self):
        logger.info("🔄 Refresh requested — external sources not yet configured")

    # ── Doctor methods ────────────────────────────────────────

    def update_doctor_profile(self, doctor_id: str, updates: Dict) -> Dict:
        """
        Creates or updates a doctor profile in the directory.
        Searches by id first, then by user_id.
        If not found, creates a new entry using doctor_id as the key.
        """
        # Find existing entry
        real_id = None
        if doctor_id in self.professionals:
            real_id = doctor_id
        else:
            for pid, prof in self.professionals.items():
                if prof.get("user_id") == doctor_id:
                    real_id = pid
                    break

        if real_id:
            # Update existing
            self.professionals[real_id].update(updates)
            self.professionals[real_id]["updated_at"] = datetime.datetime.now().isoformat()
        else:
            # Create new entry — use doctor_id as the directory id
            new_entry = {
                "id":         doctor_id,
                "user_id":    doctor_id,
                "created_at": datetime.datetime.now().isoformat(),
                "updated_at": datetime.datetime.now().isoformat(),
                **updates,
            }
            self.professionals[doctor_id] = new_entry
            real_id = doctor_id
            logger.info("✅ Nouveau médecin ajouté à l'annuaire : %s", doctor_id)

        self._save_data()
        logger.info("✅ Profil médecin mis à jour : %s", real_id)
        return {"success": True, "professional": self.professionals[real_id]}

    def get_doctor_hours(self, doctor_id: str) -> Dict:
        """Get working hours for a doctor."""
        prof = self.professionals.get(doctor_id)
        if not prof:
            # Try by user_id
            for p in self.professionals.values():
                if p.get("user_id") == doctor_id:
                    prof = p
                    break
        if not prof:
            return {"success": False, "error": "Médecin non trouvé"}
        return {"success": True, "hours": prof.get("working_hours", [])}

    def update_doctor_hours(self, doctor_id: str, hours: list) -> Dict:
        """Update working hours for a doctor."""
        real_id = None
        if doctor_id in self.professionals:
            real_id = doctor_id
        else:
            for pid, prof in self.professionals.items():
                if prof.get("user_id") == doctor_id:
                    real_id = pid
                    break

        if not real_id:
            return {"success": False, "error": "Médecin non trouvé"}

        self.professionals[real_id]["working_hours"] = hours
        self.professionals[real_id]["updated_at"] = datetime.datetime.now().isoformat()
        self._save_data()
        logger.info("✅ Horaires mis à jour : %s", real_id)
        return {"success": True}


# ══════════════════════════════════════════════════════════════
# REQUEST HANDLER
# ══════════════════════════════════════════════════════════════

async def handle_request(agent: SfaxDirectoryAgent,
                          capability: str, data: Dict) -> Dict:
    try:
        if capability == "doctor.update_profile":
            return await asyncio.to_thread(
                agent.update_doctor_profile,
                data.get("doctor_id", ""),
                data.get("updates", {}),
            )

        if capability == "doctor.get_hours":
            return await asyncio.to_thread(
                agent.get_doctor_hours,
                data.get("doctor_id", ""),
            )

        if capability == "doctor.update_hours":
            return await asyncio.to_thread(
                agent.update_doctor_hours,
                data.get("doctor_id", ""),
                data.get("hours", []),
            )

        if capability == "directory.search":
            # ✅ Extract query from message if provided
            query = data.get("query", "")
            message = data.get("message", "")
            
            # If message provided instead of query, use it
            if message and not query:
                query = message
            
            location = None
            if data.get("latitude") and data.get("longitude"):
                location = Coordinates(lat=data["latitude"], lng=data["longitude"])
            results = await asyncio.to_thread(
                agent.search_professionals,
                query,
                data.get("specialty"),
                location,
                data.get("radius_km", 5.0),
            )
            return {"success": True, "results": results, "count": len(results), "query": query}

        if capability == "directory.get_professional":
            result = await asyncio.to_thread(
                agent.get_professional_details,
                data.get("professional_id"),
            )
            if result:
                return {"success": True, **result}
            return {"success": False, "error": "Professionnel non trouvé"}

        if capability == "directory.nearby":
            result = await asyncio.to_thread(
                agent.get_nearby_healthcare,
                data.get("latitude", 34.740),
                data.get("longitude", 10.760),
                data.get("radius_km", 5.0),
                data.get("types"),
            )
            return {"success": True, **result}

        if capability == "directory.pharmacies_garde":
            location = None
            if data.get("latitude") and data.get("longitude"):
                location = Coordinates(lat=data["latitude"], lng=data["longitude"])
            results = await asyncio.to_thread(
                agent.get_duty_pharmacies,
                data.get("date"),
                location,
                data.get("radius_km", 10.0),
            )
            return {"success": True, "results": results, "count": len(results)}

        if capability == "directory.export_map":
            result = await asyncio.to_thread(agent.export_for_map)
            return {"success": True, **result}

        if capability == "directory.get_facility":
            result = await asyncio.to_thread(
                agent.get_facility_details,
                data.get("facility_id"),
            )
            if result:
                return {"success": True, **result}
            return {"success": False, "error": "Établissement non trouvé"}

        if capability == "directory.refresh":
            await asyncio.to_thread(agent.refresh_from_sources)
            return {"success": True, "message": "Refresh lancé"}

        return {"success": False, "error": f"Capability inconnue: {capability}"}

    except Exception as e:
        logger.error("❌ Handler error [%s]: %s", capability, e)
        return {"success": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = SfaxDirectoryAgent()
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
                        "description":  "Annuaire médical de Sfax",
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