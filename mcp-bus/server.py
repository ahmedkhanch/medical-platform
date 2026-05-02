"""
mcp_bus.py - Bus MCP central with response routing fix.
"""

import asyncio
import json
import logging
import uuid
import os
import sqlite3
from typing import Dict, Optional
from datetime import datetime

import websockets
from websockets.server import WebSocketServerProtocol

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("mcp_bus")

HOST = "localhost"
PORT = 8765


# ══════════════════════════════════════════════════════════════
# DATA LOADER - Load real patients and doctors
# ══════════════════════════════════════════════════════════════

def load_patients():
    """Load patient data from SQLite database"""
    try:
        db_path = os.path.join(os.path.dirname(__file__), "..", "data", "databases", "medical.db")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Get all patients from users table (role='patient') + optional patient details
        cursor.execute('''
            SELECT 
                u.id, u.first_name, u.last_name, u.email, u.phone, u.created_at,
                COALESCE(p.birth_date, '1990-01-01') as birth_date,
                COALESCE(p.gender, 'unknown') as gender
            FROM users u
            LEFT JOIN patients p ON u.id = p.id
            WHERE u.role = 'patient'
        ''')
        
        patients_data = {}
        patient_ids_map = {}  # Map of patients.id -> users.id
        
        for row in cursor.fetchall():
            user_id = row['id']
            patients_data[user_id] = {
                "id": user_id,
                "first_name": row['first_name'],
                "last_name": row['last_name'],
                "email": row['email'],
                "phone": row['phone'],
                "birth_date": row['birth_date'],
                "gender": row['gender'],
                "created_at": row['created_at'],
                "medical_record": {
                    "allergies": [],
                    "operations": [],
                    "chronic_diseases": [],
                    "medications": [],
                    "vaccinations": [],
                    "health_measures": {}
                }
            }
            patient_ids_map[user_id] = user_id
        
        # Load medical records - use patient.id or user.id
        # Load allergies
        cursor.execute('SELECT patient_id, name FROM patient_allergies')
        for row in cursor.fetchall():
            pid = row[0]
            if pid in patients_data:
                patients_data[pid]["medical_record"]["allergies"].append(row[1])
        
        # Load medications
        cursor.execute('SELECT patient_id, name FROM patient_medications')
        for row in cursor.fetchall():
            pid = row[0]
            if pid in patients_data:
                patients_data[pid]["medical_record"]["medications"].append(row[1])
        
        # Load chronic diseases
        cursor.execute('SELECT patient_id, name FROM patient_chronic_diseases')
        for row in cursor.fetchall():
            pid = row[0]
            if pid in patients_data:
                patients_data[pid]["medical_record"]["chronic_diseases"].append(row[1])
        
        # Load operations
        cursor.execute('SELECT patient_id, name FROM patient_operations')
        for row in cursor.fetchall():
            pid = row[0]
            if pid in patients_data:
                patients_data[pid]["medical_record"]["operations"].append(row[1])
        
        # Load vaccinations
        cursor.execute('SELECT patient_id, vaccine FROM patient_vaccinations')
        for row in cursor.fetchall():
            pid = row[0]
            if pid in patients_data:
                patients_data[pid]["medical_record"]["vaccinations"].append(row[1])
        
        # Load health measures
        cursor.execute('SELECT patient_id, type, value, unit FROM patient_health_measures')
        for row in cursor.fetchall():
            pid = row[0]
            if pid in patients_data:
                measure_key = f"{row[1]} ({row[3]})" if row[3] else row[1]
                patients_data[pid]["medical_record"]["health_measures"][measure_key] = row[2]
        
        conn.close()
        return patients_data
    except Exception as e:
        logger.warning("⚠️ Could not load patients from SQLite: %s", e)
        return {}

def load_doctors():
    """Load doctor data from SQLite database"""
    try:
        db_path = os.path.join(os.path.dirname(__file__), "..", "data", "databases", "medical.db")
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        
        # Get all doctors (users with role='doctor')
        cursor.execute('''
            SELECT id, first_name, last_name, email, phone, created_at
            FROM users
            WHERE role = 'doctor'
        ''')
        
        doctors_data = {}
        for row in cursor.fetchall():
            doctor_id = row['id']
            doctors_data[doctor_id] = {
                "id": doctor_id,
                "first_name": row['first_name'],
                "last_name": row['last_name'],
                "name": f"{row['first_name']} {row['last_name']}",
                "email": row['email'],
                "phone": row['phone'],
                "created_at": row['created_at'],
                "specialty": "General Medicine",
                "clinic_address": "Sfax, Tunisia",
                "consultation_fee": 50.0,
                "is_verified": True,
                "is_available": True,
                "rating": 4.5
            }
        
        conn.close()
        return doctors_data
    except Exception as e:
        logger.warning("⚠️ Could not load doctors from SQLite: %s", e)
        return {}

# Load data once at startup
PATIENTS_DB = load_patients()
DOCTORS_DB = load_doctors()

logger.info("✅ Loaded %d patients and %d doctors from SQLite database", len(PATIENTS_DB), len(DOCTORS_DB))


# ══════════════════════════════════════════════════════════════
# REGISTRE
# ══════════════════════════════════════════════════════════════

class ClientRegistry:
    def __init__(self):
        self.clients: Dict[str, dict] = {}
        self.sockets: Dict[str, WebSocketServerProtocol] = {}
        # ── NEW: tracks which client is waiting for which correlation_id
        self.pending: Dict[str, WebSocketServerProtocol] = {}

    def register(self, service_id: str, info: dict, ws: WebSocketServerProtocol):
        self.clients[service_id] = info
        self.sockets[service_id] = ws
        logger.info("📋 Service enregistré : %s (%s)", service_id, info.get("type"))

    def unregister(self, service_id: str):
        self.clients.pop(service_id, None)
        self.sockets.pop(service_id, None)
        logger.info("👋 Service déconnecté : %s", service_id)

    def find_agent(self, capability: str) -> Optional[str]:
        for sid, info in self.clients.items():
            caps = info.get("capabilities", [])
            if capability in caps or any(capability.startswith(c) for c in caps):
                return sid
        return None

    def list_services(self):
        return [{"id": sid, **info} for sid, info in self.clients.items()]


registry = ClientRegistry()


# ══════════════════════════════════════════════════════════════
# MOCK HANDLERS
# ══════════════════════════════════════════════════════════════

def handle_mock(capability: str, data: dict) -> dict:
    if capability == "patient.create":
        return {"success": True, "id": str(uuid.uuid4()),
                "first_name": data.get("first_name", "Test"),
                "last_name": data.get("last_name", "Patient"),
                "email": data.get("email", ""), "role": "patient",
                "created_at": datetime.now().isoformat()}
    if capability == "patient.get":
        patient_id = data.get("patient_id", "755adf1d")
        # Try to load real patient data
        if patient_id in PATIENTS_DB:
            patient = PATIENTS_DB[patient_id]
            full_name = f"{patient.get('first_name', '')} {patient.get('last_name', '')}".strip()
            return {
                "id": patient.get("id"),
                "first_name": patient.get("first_name", ""),
                "last_name": patient.get("last_name", ""),
                "full_name": full_name,
                "email": patient.get("email", ""),
                "phone": patient.get("phone", ""),
                "birth_date": patient.get("birth_date", ""),
                "gender": patient.get("gender", ""),
                "age": patient.get("age", 0),
                "medical_record": patient.get("medical_record", {"allergies": [], "operations": [],
                                   "chronic_diseases": [], "medications": [],
                                   "vaccinations": [], "health_measures": []})
            }
        # Fallback to first patient if available
        if PATIENTS_DB:
            first_patient = list(PATIENTS_DB.values())[0]
            full_name = f"{first_patient.get('first_name', '')} {first_patient.get('last_name', '')}".strip()
            return {
                "id": first_patient.get("id"),
                "first_name": first_patient.get("first_name", ""),
                "last_name": first_patient.get("last_name", ""),
                "full_name": full_name,
                "email": first_patient.get("email", ""),
                "phone": first_patient.get("phone", ""),
                "birth_date": first_patient.get("birth_date", ""),
                "gender": first_patient.get("gender", ""),
                "age": first_patient.get("age", 0),
                "medical_record": first_patient.get("medical_record", {"allergies": [], "operations": [],
                                   "chronic_diseases": [], "medications": [],
                                   "vaccinations": [], "health_measures": []})
            }
        # Last resort mock
        return {"id": data.get("patient_id", "mock-id"), "first_name": "Mohamed",
                "last_name": "Ben Ali", "full_name": "Mohamed Ben Ali",
                "email": "patient@test.tn", "phone": "+216 22 333 444",
                "birth_date": "1990-05-15", "gender": "male", "age": 34,
                "medical_record": {"allergies": [], "operations": [],
                                   "chronic_diseases": [], "medications": [],
                                   "vaccinations": [], "health_measures": []}}
    if capability in ("patient.update", "patient.add_allergy", "patient.add_treatment",
                      "patient.add_vaccination", "patient.add_measure",
                      "patient.add_disease", "patient.add_operation",
                      "patient.remove_allergy"):
        return {"success": True, "message": f"{capability} exécuté (mock)"}
    if capability == "patient.search":
        return {"results": list(PATIENTS_DB.values()), "count": len(PATIENTS_DB)}
    if capability == "patient.get_medical_history":
        return {"summary": "Pas d'antécédents significatifs (mock)",
                "allergies": [], "medications": []}
    if capability in ("patient.export", "patient.vaccination_alerts"):
        return {"success": True, "data": {}}
    if capability == "directory.search":
        # ✅ Search doctors from users table (approved) and doctor_requests (pending)
        try:
            db_path = os.path.join(os.path.dirname(__file__), "..", "data", "databases", "medical.db")
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # Build query - search in both users (approved) and doctor_requests (pending)
            query = '''
                SELECT id, first_name, last_name, email, phone, avatar, 
                       specialty, license_number, clinic_address, description, 'approved' as source
                FROM users
                WHERE role = 'doctor'
                UNION
                SELECT id, first_name, last_name, email, phone, NULL as avatar,
                       specialty, license_number, clinic_address, description, 'pending' as source
                FROM doctor_requests
                WHERE status IN ('pending', 'approved')
            '''
            params = []
            
            # Apply filters
            specialty = data.get("specialty")
            district = data.get("district")  # Not in current schema, but keep for future
            search = data.get("q")
            
            where_clauses = []
            
            if specialty:
                where_clauses.append("specialty = ?")
                params.append(specialty)
            
            if search:
                where_clauses.append("(first_name LIKE ? OR last_name LIKE ? OR specialty LIKE ?)")
                search_param = f"%{search}%"
                params.extend([search_param, search_param, search_param])
            
            if where_clauses:
                query += " WHERE " + " AND ".join(where_clauses)
            
            # Pagination
            page = data.get("page", 1)
            limit = data.get("limit", 10)
            offset = (page - 1) * limit
            query += f" ORDER BY last_name ASC LIMIT {limit} OFFSET {offset}"
            
            cursor.execute(query, params)
            rows = cursor.fetchall()
            
            # Get total count
            count_query = '''
                SELECT COUNT(*) as count FROM (
                    SELECT id FROM users WHERE role = 'doctor'
                    UNION
                    SELECT id FROM doctor_requests WHERE status IN ('pending', 'approved')
                )
            '''
            count_params = []
            if where_clauses:
                count_query = '''
                    SELECT COUNT(*) as count FROM (
                        SELECT id FROM users WHERE role = 'doctor'
                        UNION
                        SELECT id FROM doctor_requests WHERE status IN ('pending', 'approved')
                    ) WHERE 1=1
                '''
                # This is simplified - in production you'd need better query building
                count_params = params
            
            cursor.execute(count_query)
            total = cursor.fetchone()['count']
            conn.close()
            
            results = []
            for row in rows:
                results.append({
                    'id': row['id'],
                    'professional_id': row['id'],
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
                })
            
            logger.info(f"✅ Found {len(results)} doctors matching filters")
            return {"results": results, "count": total}
        except Exception as e:
            logger.error(f"❌ Error searching doctors: {e}")
            return {"results": [], "count": 0}
    if capability == "directory.get_professional":
        # ✅ Query users table (approved doctors) or doctor_requests (pending)
        try:
            doc_id = data.get("professional_id")
            if not doc_id:
                return {"success": False, "error": "professional_id required"}
            
            db_path = os.path.join(os.path.dirname(__file__), "..", "data", "databases", "medical.db")
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            
            # First try to find in users table (approved doctors)
            cursor.execute('''
                SELECT * FROM users
                WHERE (id = ? OR email = ?) AND role = 'doctor'
                LIMIT 1
            ''', (doc_id, doc_id))
            
            row = cursor.fetchone()
            if row:
                doctor_data = {
                    'success': True,
                    'id': row['id'],
                    'professional_id': row['id'],
                    'first_name': row['first_name'],
                    'last_name': row['last_name'],
                    'email': row['email'],
                    'phone': row['phone'],
                    'avatar': row['avatar'],
                    'specialty': '',  # Not in users table, get from doctor_requests if exists
                    'license_number': '',
                    'clinic_address': '',
                    'description': '',
                    'working_hours': [],
                }
                
                # Try to get additional info from doctor_requests if this doctor was registered recently
                cursor.execute('''
                    SELECT specialty, license_number, clinic_address, description, extra_data
                    FROM doctor_requests
                    WHERE user_id = ? OR email = ?
                    ORDER BY created_at DESC
                    LIMIT 1
                ''', (doc_id, row['email']))
                
                req = cursor.fetchone()
                if req:
                    doctor_data['specialty'] = req['specialty']
                    doctor_data['license_number'] = req['license_number']
                    doctor_data['clinic_address'] = req['clinic_address']
                    doctor_data['description'] = req['description']
                    
                    # Parse extra_data for working_hours
                    if req['extra_data']:
                        try:
                            extra = json.loads(req['extra_data'])
                            doctor_data['working_hours'] = extra.get('working_hours', [])
                        except:
                            pass
                
                conn.close()
                logger.info(f"✅ Found approved doctor {doc_id}")
                return doctor_data
            
            # If not found in users, check doctor_requests (pending registration)
            cursor.execute('''
                SELECT * FROM doctor_requests
                WHERE (id = ? OR email = ?)
                LIMIT 1
            ''', (doc_id, doc_id))
            
            req = cursor.fetchone()
            if req:
                extra = {}
                if req['extra_data']:
                    try:
                        extra = json.loads(req['extra_data'])
                    except:
                        pass
                
                doctor_data = {
                    'success': True,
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
                    'status': req['status'],  # pending/approved/rejected
                }
                conn.close()
                logger.info(f"✅ Found pending doctor {doc_id} (status: {req['status']})")
                return doctor_data
            
            conn.close()
            logger.warning(f"⚠️ Doctor {doc_id} not found in users or doctor_requests")
            return {"success": False, "error": f"Doctor {doc_id} not found"}
        except Exception as e:
            logger.error(f"❌ Error fetching doctor: {e}")
            return {"success": False, "error": str(e)}
    if capability in ("directory.nearby", "directory.pharmacies_garde"):
        return {"results": [], "count": 0}
    if capability == "directory.export_map":
        return {"type": "FeatureCollection", "features": []}
    if capability in ("directory.refresh", "directory.get_facility"):
        return {"success": True}
    if capability == "doctor.update_profile":
        return {"success": True, "message": f"{capability} exécuté (mock)"}
    if capability == "doctor.update_hours":
        # ✅ Save working hours to database in extra_data JSON
        try:
            doctor_id = data.get("doctor_id")
            hours = data.get("hours", [])
            if doctor_id and hours:
                db_path = os.path.join(os.path.dirname(__file__), "..", "data", "databases", "medical.db")
                conn = sqlite3.connect(db_path)
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                
                # Try to update doctor_requests first (pending doctor)
                cursor.execute("""
                    SELECT extra_data FROM doctor_requests WHERE id = ?
                """, (doctor_id,))
                req = cursor.fetchone()
                
                if req:
                    # Update in doctor_requests
                    extra_data = {}
                    if req['extra_data']:
                        try:
                            extra_data = json.loads(req['extra_data'])
                        except:
                            pass
                    extra_data['working_hours'] = hours
                    cursor.execute(
                        "UPDATE doctor_requests SET extra_data = ? WHERE id = ?",
                        (json.dumps(extra_data), doctor_id)
                    )
                else:
                    # Try users table (approved doctor)
                    cursor.execute("""
                        SELECT extra_data FROM users WHERE id = ? AND role = 'doctor'
                    """, (doctor_id,))
                    user = cursor.fetchone()
                    
                    if user:
                        extra_data = {}
                        if user['extra_data']:
                            try:
                                extra_data = json.loads(user['extra_data'])
                            except:
                                pass
                        extra_data['working_hours'] = hours
                        cursor.execute(
                            "UPDATE users SET extra_data = ? WHERE id = ?",
                            (json.dumps(extra_data), doctor_id)
                        )
                
                conn.commit()
                conn.close()
                logger.info(f"✅ Saved working hours for doctor {doctor_id}")
                return {"success": True, "message": "Horaires sauvegardés"}
        except Exception as e:
            logger.error(f"❌ Error saving working hours: {e}")
        return {"success": True, "message": "doctor.update_hours exécuté (mock)"}
    if capability == "doctor.get_hours":
        return {"hours": [
            {"day": d, "is_open": d not in ("saturday", "sunday"),
             "open_time": "08:00", "close_time": "17:00"}
            for d in ["monday", "tuesday", "wednesday", "thursday",
                      "friday", "saturday", "sunday"]
        ]}
    if capability == "appointment.create":
        return {"success": True, "id": str(uuid.uuid4()), "status": "pending",
                "date": data.get("date", ""), "time": data.get("time", ""),
                "created_at": datetime.now().isoformat()}
    if capability == "appointment.get_by_patient":
        return [{"id": "appt1", "patient_id": data.get("patient_id"),
                 "doctor_id": "doc1", "date": "2026-04-10", "time": "10:00",
                 "status": "confirmed", "created_at": datetime.now().isoformat()}]
    if capability == "appointment.get_by_doctor":
        # ✅ Return actual appointments for the doctor from database
        try:
            doctor_id = data.get("doctor_id")
            date_filter = data.get("date")  # Optional date filter
            if doctor_id:
                db_path = os.path.join(os.path.dirname(__file__), "..", "data", "databases", "medical.db")
                conn = sqlite3.connect(db_path)
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                
                if date_filter:
                    cursor.execute('''
                        SELECT * FROM appointments
                        WHERE doctor_id = ? AND date = ?
                        ORDER BY time ASC
                    ''', (doctor_id, date_filter))
                else:
                    cursor.execute('''
                        SELECT * FROM appointments
                        WHERE doctor_id = ?
                        ORDER BY date DESC, time DESC
                    ''', (doctor_id,))
                
                appointments = []
                for row in cursor.fetchall():
                    appointments.append({
                        'id': row['id'],
                        'doctor_id': row['doctor_id'],
                        'patient_id': row['patient_id'],
                        'date': row['date'],
                        'time': row['time'],
                        'status': row['status'],
                        'created_at': row['created_at'],
                    })
                
                conn.close()
                logger.info(f"✅ Found {len(appointments)} appointments for doctor {doctor_id}")
                return appointments
        except Exception as e:
            logger.error(f"❌ Error fetching doctor appointments: {e}")
        
        return []
    if capability == "appointment.available_slots":
        # ✅ Actually calculate available slots instead of hardcoded list
        try:
            doctor_id = data.get("doctor_id")
            date = data.get("date")
            if doctor_id and date:
                # Load booked appointments for this date
                db_path = os.path.join(os.path.dirname(__file__), "..", "data", "databases", "medical.db")
                conn = sqlite3.connect(db_path)
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                
                # Get all appointments for this doctor on this date
                cursor.execute('''
                    SELECT time FROM appointments
                    WHERE doctor_id = ? AND date = ? 
                    AND status NOT IN ('cancelled', 'missed')
                ''', (doctor_id, date))
                
                booked_times = {row['time'] for row in cursor.fetchall()}
                conn.close()
                
                # Generate all slots (9am-5pm in 30-min intervals)
                all_slots = [f"{h:02d}:{m}" for h in range(9, 17) for m in ('00', '30')]
                available_slots = [s for s in all_slots if s not in booked_times]
                
                logger.info(f"✅ Available slots for {doctor_id} on {date}: {len(available_slots)}/{len(all_slots)}")
                return {"slots": available_slots}
        except Exception as e:
            logger.error(f"❌ Error calculating available slots: {e}")
        
        # Fallback to hardcoded if error
        return {"slots": ["08:00", "08:30", "09:00", "09:30", "10:00",
                          "14:00", "14:30", "15:00", "15:30", "16:00"]}
    if capability in ("appointment.cancel", "appointment.confirm"):
        return {"success": True}
    if capability == "admin.get_stats":
        return {"total_patients": 12, "total_doctors": 5, "pending_requests": 2,
                "total_appointments": 34, "today_appointments": 3, "active_alerts": 1}
    if capability == "admin.get_doctor_requests":
        return {"requests": []}
    if capability in ("admin.approve_doctor_request", "admin.reject_doctor_request",
                      "admin.suspend_doctor", "admin.unsuspend_doctor"):
        return {"success": True}
    if capability == "admin.get_all_doctors":
        return {"doctors": [], "total": 0}
    if capability == "assistant.get_conversation":
        return {"id": data.get("user_id", "anon"), "messages": [],
                "created_at": datetime.now().isoformat()}
    if capability == "epidemic.get_bulletin":
        return {"bulletin": f"Bulletin sanitaire Sfax — {datetime.now().strftime('%d/%m/%Y')}\nSituation stable."}
    if capability == "epidemic.get_alerts":
        return {"alerts": [], "count": 0}
    if capability in ("epidemic.get_campaigns", "epidemic.get_risk_level",
                      "epidemic.get_patient_alerts"):
        return {"campaigns": [], "risk_level": "low", "alerts": []}
    if capability == "emergency.trigger":
        return {"success": True, "alert_id": str(uuid.uuid4()), "message": "Alerte enregistrée"}
    if capability in ("protocols.get", "protocols.search", "protocols.emergency"):
        return {"protocols": [], "protocol": None, "results": []}
    if capability in ("voice.recognize", "voice.synthesize", "rag.query"):
        return {"success": False, "message": f"{capability} nécessite un agent réel"}
    return {"success": True, "message": f"Mock: {capability}", "data": data}


# ══════════════════════════════════════════════════════════════
# HANDLER PRINCIPAL
# ══════════════════════════════════════════════════════════════

async def handle_client(ws: WebSocketServerProtocol):
    service_id = None
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await ws.send(json.dumps({"type": "error", "message": "JSON invalide"}))
                continue

            msg_type = msg.get("type")

            # ── Register ──────────────────────────────────────
            if msg_type == "register":
                service    = msg.get("service", {})
                service_id = service.get("service_id", str(uuid.uuid4()))
                registry.register(service_id, service, ws)
                await ws.send(json.dumps({
                    "type":       "registered",
                    "service_id": service_id,
                    "message":    f"Bienvenue sur le bus MCP, {service_id}",
                }))
                continue

            # ── Request ───────────────────────────────────────
            if msg_type == "request":
                correlation_id = msg.get("correlation_id")
                payload        = msg.get("payload", {})
                capability     = payload.get("capability", "")
                data           = payload.get("data", {})

                logger.info("📨 %s → %s", msg.get("from", "?"), capability)

                agent_id = registry.find_agent(capability)

                if agent_id and agent_id in registry.sockets:
                    # ── NEW: remember who to send the response to
                    registry.pending[correlation_id] = ws
                    try:
                        await registry.sockets[agent_id].send(json.dumps(msg))
                        logger.info("   ↪ Forwardé à l'agent %s", agent_id)
                    except Exception as e:
                        logger.error("   ❌ Forward échoué : %s", e)
                        registry.pending.pop(correlation_id, None)
                        result = handle_mock(capability, data)
                        await ws.send(json.dumps({
                            "type":           "response",
                            "correlation_id": correlation_id,
                            "payload":        result,
                        }))
                else:
                    logger.info("   ↪ Mock (aucun agent pour '%s')", capability)
                    result = handle_mock(capability, data)
                    await ws.send(json.dumps({
                        "type":           "response",
                        "correlation_id": correlation_id,
                        "payload":        result,
                    }))
                continue

            # ── Response (from agent back to bus) ─────────────
            if msg_type == "response":
                correlation_id = msg.get("correlation_id")
                # ── NEW: route response back to original requester
                requester_ws = registry.pending.pop(correlation_id, None)
                if requester_ws:
                    try:
                        await requester_ws.send(json.dumps(msg))
                        logger.info("   ↩ Réponse routée (corr: %s)", correlation_id)
                    except Exception as e:
                        logger.error("   ❌ Réponse non envoyée : %s", e)
                else:
                    logger.warning("   ⚠️ Réponse orpheline (corr: %s)", correlation_id)
                continue

            # ── Ping ──────────────────────────────────────────
            if msg_type == "ping":
                await ws.send(json.dumps({"type": "pong"}))
                continue

            # ── List services ─────────────────────────────────
            if msg_type == "list_services":
                await ws.send(json.dumps({
                    "type":     "services",
                    "services": registry.list_services(),
                }))
                continue

            logger.debug("Message inconnu (type=%s)", msg_type)

    except websockets.exceptions.ConnectionClosed:
        pass
    except Exception as e:
        logger.error("❌ Erreur client %s : %s", service_id, e)
    finally:
        if service_id:
            registry.unregister(service_id)


# ══════════════════════════════════════════════════════════════
# DÉMARRAGE
# ══════════════════════════════════════════════════════════════

async def main():
    logger.info("🚀 Bus MCP démarré sur ws://%s:%d", HOST, PORT)
    logger.info("   Mode : mock (répond à toutes les capabilities sans agents réels)")
    logger.info("   Arrêter avec CTRL+C")

    # Configure longer timeouts for long-running operations (RAG + LLM)
    # ping_interval: send ping every 10s (keep connection alive during processing)
    # ping_timeout: wait 5s for pong response before considering connection dead
    # close_timeout: wait 10s for close handshake before force-closing
    # max_size: increase to 1MB for large RAG responses
    async with websockets.serve(
        handle_client, 
        HOST, 
        PORT,
        ping_interval=10,       # Send keepalive ping every 10 seconds (aggressive keepalive)
        ping_timeout=5,         # Wait 5 seconds for pong response
        close_timeout=10,       # Wait 10 seconds for close handshake
        max_size=1024 * 1024,   # Allow 1MB messages for large RAG responses
    ):
        await asyncio.Future()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("👋 Bus MCP arrêté")
        