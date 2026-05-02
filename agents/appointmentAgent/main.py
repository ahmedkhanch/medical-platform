"""
agents/appointmentAgent/main.py
Agent de Prise de Rendez-vous Médicaux — connecté au bus MCP via WebSocket.

Capabilities :
  - appointment.create
  - appointment.get_by_patient
  - appointment.get_by_doctor
  - appointment.available_slots
  - appointment.cancel
  - appointment.confirm
  - appointment.register_doctor   ← NEW
  - appointment.register_patient  ← NEW
"""

import os
import json
import datetime
import uuid
import smtplib
import logging
import threading
import asyncio
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Dict, List, Optional
from enum import Enum

import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(name)s — %(message)s",
)
logger = logging.getLogger("appointment_agent")

BUS_URL      = os.getenv("MCP_BUS_URL", "ws://localhost:8765")
SERVICE_ID   = "appointment_agent"
CAPABILITIES = [
    "appointment.create",
    "appointment.get_by_patient",
    "appointment.get_by_doctor",
    "appointment.available_slots",
    "appointment.cancel",
    "appointment.confirm",
    "appointment.register_doctor",   # ✅ new
    "appointment.register_patient",  # ✅ new
]

# Store files inside data/ folder
DATA_DIR       = "data/appointments"
APPOINTMENTS_F = os.path.join(DATA_DIR, "appointments.json")
PATIENTS_F     = os.path.join(DATA_DIR, "patients.json")
DOCTORS_F      = os.path.join(DATA_DIR, "doctors.json")


class AppointmentStatus(Enum):
    PENDING   = "pending"
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"
    COMPLETED = "completed"
    MISSED    = "missed"


class ReminderType(Enum):
    SMS   = "sms"
    EMAIL = "email"
    BOTH  = "both"


class NotificationChannel(Enum):
    SMS      = "sms"
    EMAIL    = "email"
    WHATSAPP = "whatsapp"


# ══════════════════════════════════════════════════════════════
# SMS SERVICE
# ══════════════════════════════════════════════════════════════

class SmsService:
    def __init__(self, provider: str = "twilio", config: Dict = None):
        self.provider  = provider
        self.config    = config or {}
        self.simulated = not bool(self.config.get('account_sid'))
        if provider == "twilio" and not self.simulated:
            try:
                from twilio.rest import Client
                self.client = Client(self.config['account_sid'], self.config['auth_token'])
            except ImportError:
                logger.warning("⚠️ twilio non installé — mode simulation activé")
                self.simulated = True

    def send_sms(self, to: str, message: str) -> bool:
        try:
            if self.simulated:
                logger.info("📱 [SIM-SMS] → %s : %s...", to, message[:80])
                return True
            self.client.messages.create(body=message, from_=self.config.get('from_number'), to=to)
            return True
        except Exception as e:
            logger.error("❌ SMS error to %s : %s", to, e)
            return False


# ══════════════════════════════════════════════════════════════
# EMAIL SERVICE
# ══════════════════════════════════════════════════════════════

class EmailService:
    def __init__(self, smtp_config: Dict = None):
        self.smtp_config = smtp_config or {
            'host':     os.getenv('SMTP_HOST',     'smtp.gmail.com'),
            'port':     int(os.getenv('SMTP_PORT', '587')),
            'user':     os.getenv('SMTP_USER',     ''),
            'password': os.getenv('SMTP_PASSWORD', ''),
            'from':     os.getenv('SMTP_FROM',     'rendezvous@cabinet-medical.tn'),
        }
        self.simulated = not bool(self.smtp_config.get('user'))

    def send_email(self, to: str, subject: str, body: str, html: bool = False) -> bool:
        try:
            if self.simulated:
                logger.info("📧 [SIM-EMAIL] → %s | %s", to, subject)
                return True
            msg = MIMEMultipart()
            msg['From']    = self.smtp_config['from']
            msg['To']      = to
            msg['Subject'] = subject
            msg.attach(MIMEText(body, 'html' if html else 'plain'))
            with smtplib.SMTP(self.smtp_config['host'], self.smtp_config['port']) as server:
                server.starttls()
                server.login(self.smtp_config['user'], self.smtp_config['password'])
                server.send_message(msg)
            return True
        except Exception as e:
            logger.error("❌ Email error to %s : %s", to, e)
            return False


# ══════════════════════════════════════════════════════════════
# APPOINTMENT AGENT
# ══════════════════════════════════════════════════════════════

class AppointmentAgent:
    def __init__(self):
        os.makedirs(DATA_DIR, exist_ok=True)

        self.appointments: Dict[str, Dict] = self._load(APPOINTMENTS_F)
        self.patients:     Dict[str, Dict] = self._load(PATIENTS_F)
        self.doctors:      Dict[str, Dict] = self._load(DOCTORS_F)

        self.sms_service   = SmsService()
        self.email_service = EmailService()

        self._stop_event = threading.Event()
        threading.Thread(target=self._reminder_worker, daemon=True).start()
        logger.info("✅ Agent de rendez-vous initialisé — %d doctors, %d patients, %d appointments",
                    len(self.doctors), len(self.patients), len(self.appointments))

    def _load(self, filename: str) -> Dict[str, Dict]:
        if os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as f:
                    raw = json.load(f)
                if isinstance(raw, list):
                    return {item['id']: item for item in raw if 'id' in item}
                if isinstance(raw, dict):
                    return raw
            except Exception as e:
                logger.error("❌ Load error %s : %s", filename, e)
        return {}

    def _save(self, filename: str, data: Dict[str, Dict]):
        with open(filename, 'w', encoding='utf-8') as f:
            json.dump(list(data.values()), f, indent=2, ensure_ascii=False)

    def _save_appointments(self):
        """Save appointments to both JSON file and SQLite database"""
        # Save to JSON
        self._save(APPOINTMENTS_F, self.appointments)
        
        # ✅ Also save to SQLite database
        try:
            import sqlite3
            db_path = os.path.join(os.path.dirname(__file__), "..", "..", "data", "databases", "medical.db")
            conn = sqlite3.connect(db_path)
            cursor = conn.cursor()
            
            for apt_id, apt in self.appointments.items():
                cursor.execute('''
                    INSERT OR REPLACE INTO appointments 
                    (id, doctor_id, patient_id, date, time, status, created_at, reason)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    apt_id,
                    apt.get('doctor_id'),
                    apt.get('patient_id'),
                    apt.get('date'),
                    apt.get('time'),
                    apt.get('status'),
                    apt.get('created_at'),
                    apt.get('reason', '')
                ))
            
            conn.commit()
            conn.close()
            logger.info(f"✅ Saved {len(self.appointments)} appointments to database")
        except Exception as e:
            logger.error(f"❌ Error saving appointments to database: {e}")
    
    def _save_patients(self):     self._save(PATIENTS_F,     self.patients)
    def _save_doctors(self):      self._save(DOCTORS_F,      self.doctors)

    # ── Doctor registration ───────────────────────────────────

    def register_doctor(self, doctor_data: Dict) -> Dict:
        """Register or update a doctor in the appointment system."""
        doctor_id = doctor_data.get("id") or doctor_data.get("user_id")
        if not doctor_id:
            return {"success": False, "error": "Doctor ID required"}

        existing = self.doctors.get(doctor_id, {})
        self.doctors[doctor_id] = {
            **existing,
            "id":         doctor_id,
            "first_name": doctor_data.get("first_name", existing.get("first_name", "")),
            "last_name":  doctor_data.get("last_name",  existing.get("last_name", "")),
            "specialty":  doctor_data.get("specialty",  existing.get("specialty", "")),
            "phone":      doctor_data.get("phone",      existing.get("phone", "")),
            "email":      doctor_data.get("email",      existing.get("email", "")),
            "registered_at": datetime.datetime.now().isoformat(),
        }
        self._save_doctors()
        logger.info("✅ Doctor registered in appointment agent: %s", doctor_id)
        return {"success": True, "doctor_id": doctor_id}

    # ── Patient registration ──────────────────────────────────

    def register_patient(self, patient_data: Dict) -> Dict:
        """Register or update a patient in the appointment system."""
        patient_id = patient_data.get("id") or patient_data.get("user_id")
        if not patient_id:
            return {"success": False, "error": "Patient ID required"}

        existing = self.patients.get(patient_id, {})
        self.patients[patient_id] = {
            **existing,
            "id":         patient_id,
            "first_name": patient_data.get("first_name", existing.get("first_name", "")),
            "last_name":  patient_data.get("last_name",  existing.get("last_name", "")),
            "phone":      patient_data.get("phone",      existing.get("phone", "")),
            "email":      patient_data.get("email",      existing.get("email", "")),
            "registered_at": datetime.datetime.now().isoformat(),
        }
        self._save_patients()
        logger.info("✅ Patient registered in appointment agent: %s", patient_id)
        return {"success": True, "patient_id": patient_id}

    # ── Slots ─────────────────────────────────────────────────

    def get_available_slots(self, doctor_id: str, date: str) -> List[str]:
        """
        Returns available slots for a doctor on a given date.
        ✅ If doctor not registered, returns default slots anyway
        so patients can still book without explicit doctor registration.
        """
        all_slots = [
            f"{h:02d}:{m}"
            for h in range(9, 17)
            for m in ('00', '30')
        ]
        booked = {
            apt['time']
            for apt in self.appointments.values()
            if (apt['doctor_id'] == doctor_id
                and apt['date'] == date
                and apt['status'] not in [
                    AppointmentStatus.CANCELLED.value,
                    AppointmentStatus.MISSED.value,
                ])
        }
        return [s for s in all_slots if s not in booked]

    # ── Message Parsing ──────────────────────────────────────────
    
    def parse_appointment_request(self, message: str, user_id: str) -> Dict:
        """
        Parse natural language appointment request and extract appointment details.
        Returns dict with: doctor_first_name, doctor_last_name, doctor_id, date, time, patient_id
        """
        import re
        from datetime import datetime, timedelta
        
        message_lower = message.lower()
        result = {
            "doctor_first_name": None,
            "doctor_last_name": None,
            "doctor_id": None,
            "date": None,
            "time": None,
            "patient_id": user_id,
            "reason": "Consultation",
        }
        
        try:
            # Extract doctor name patterns: "Dr X", "with Dr X", "doctor X"
            doctor_patterns = [
                r"(?:with\s+)?dr\.?\s+(\w+)\s+(\w+)",  # Dr. Sami Trabelsi
                r"(?:with\s+)?doctor\s+(\w+)\s+(\w+)",  # doctor Sami Trabelsi
                r"(?:with\s+)?(?:dr|doctor)\s+(\w+)",   # Dr Sami (single name)
            ]
            
            doctor_found = False
            for pattern in doctor_patterns:
                match = re.search(pattern, message_lower, re.IGNORECASE)
                if match:
                    if len(match.groups()) == 2:
                        result["doctor_first_name"] = match.group(1).capitalize()
                        result["doctor_last_name"] = match.group(2).capitalize()
                    else:
                        result["doctor_first_name"] = match.group(1).capitalize()
                    doctor_found = True
                    break
            
            if not doctor_found:
                logger.warning("⚠️ Could not extract doctor name from: %s", message)
            
            # Extract time patterns: "10 AM", "10:00", "10h"
            time_patterns = [
                r"(\d{1,2})\s*(?:am|a\.m\.|h)",     # 10 AM, 10h
                r"(\d{1,2}):(\d{2})",                 # 10:30
            ]
            
            time_found = False
            for pattern in time_patterns:
                match = re.search(pattern, message_lower)
                if match:
                    if len(match.groups()) == 2:
                        result["time"] = f"{match.group(1).zfill(2)}:{match.group(2)}"
                    else:
                        result["time"] = f"{match.group(1).zfill(2)}:00"
                    time_found = True
                    break
            
            if not time_found:
                result["time"] = "10:00"  # Default time
                logger.info("⚠️ No time found, using default 10:00")
            
            # Extract date patterns: "Wednesday", "next week", "tomorrow", "2026-04-24"
            today = datetime.now().date()
            
            # Check for ISO date format
            date_match = re.search(r"(\d{4})-(\d{2})-(\d{2})", message)
            if date_match:
                result["date"] = date_match.group(0)
            else:
                # Day names mapping
                day_names = {
                    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
                    "friday": 4, "saturday": 5, "sunday": 6,
                    "lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3,
                    "vendredi": 4, "samedi": 5, "dimanche": 6,
                }
                
                # Check for specific day mentions
                for day_name, day_idx in day_names.items():
                    if day_name in message_lower:
                        # Calculate next occurrence of that day
                        current_day = today.weekday()
                        days_ahead = day_idx - current_day
                        
                        if days_ahead <= 0:  # Target day already happened this week
                            days_ahead += 7
                        
                        target_date = today + timedelta(days=days_ahead)
                        result["date"] = target_date.isoformat()
                        break
            
            if not result["date"]:
                # Default to tomorrow
                result["date"] = (today + timedelta(days=1)).isoformat()
                logger.info("⚠️ No date found, using tomorrow: %s", result["date"])
            
            # Try to find doctor_id from existing doctors list
            if result["doctor_first_name"]:
                doctor_first_lower = result["doctor_first_name"].lower()
                for doc_id, doc in self.doctors.items():
                    doc_first_lower = doc.get('first_name', '').lower()
                    doc_last_lower = doc.get('last_name', '').lower()
                    
                    # Match by first+last or first name only
                    if (result["doctor_last_name"] and 
                        doc_first_lower == doctor_first_lower and 
                        doc_last_lower == result["doctor_last_name"].lower()):
                        result["doctor_id"] = doc_id
                        break
                    elif doc_first_lower == doctor_first_lower:
                        result["doctor_id"] = doc_id
                        break
            
            if not result["doctor_id"]:
                # Auto-generate a doctor_id from name
                first = result["doctor_first_name"] or "dr"
                last = result["doctor_last_name"] or ""
                result["doctor_id"] = f"{first.lower()}-{last.lower()}-{uuid.uuid4().hex[:8]}"
                logger.info("⚠️ Doctor not found in system, auto-generating ID: %s", result["doctor_id"])
            
            logger.info("✅ Parsed appointment: %s %s on %s at %s", 
                       result["doctor_first_name"], result["doctor_last_name"],
                       result["date"], result["time"])
            
            return result
            
        except Exception as e:
            logger.error("❌ Error parsing appointment message: %s", e)
            return result

    # ── Appointments ──────────────────────────────────────────

    def book_appointment(self, patient_id: str, doctor_id: str,
                          date: str, time: str,
                          reason: Optional[str] = None,
                          notes: Optional[str] = None,
                          method: Optional[str] = None,
                          contact_mode: Optional[str] = None,
                          share_data: bool = False,
                          doctor_first_name: Optional[str] = None,  # From frontend
                          doctor_last_name: Optional[str] = None,   # From frontend
                          patient_first_name: Optional[str] = None, # From frontend
                          patient_last_name: Optional[str] = None,  # From frontend
                          reminder_type: ReminderType = ReminderType.BOTH) -> Dict:
        """
        Books an appointment.
        ✅ Auto-registers unknown doctors/patients with minimal data
        so booking never fails due to missing registrations.
        ✅ Uses doctor name from frontend if provided to avoid "Dr. " only issue
        ✅ Uses patient name from frontend if provided for proper display in doctor view
        """
        # ✅ Auto-register or update doctor with provided name
        if doctor_id not in self.doctors:
            self.doctors[doctor_id] = {
                "id":           doctor_id,
                "first_name":   doctor_first_name or "Dr.",
                "last_name":    doctor_last_name or "",
                "specialty":    "",
                "phone":        "",
                "email":        "",
                "registered_at": datetime.datetime.now().isoformat(),
            }
            self._save_doctors()
            logger.info(f"⚠️ Auto-registered doctor: {doctor_id} as '{doctor_first_name or 'Dr.'} {doctor_last_name or ''}'")
        else:
            # Update doctor name if provided and different from current
            doctor = self.doctors[doctor_id]
            needs_update = False
            
            if doctor_first_name and doctor_first_name != doctor.get('first_name'):
                doctor['first_name'] = doctor_first_name
                needs_update = True
            
            if doctor_last_name and doctor_last_name != doctor.get('last_name'):
                doctor['last_name'] = doctor_last_name
                needs_update = True
            
            if needs_update:
                self._save_doctors()
                logger.info(f"✅ Updated doctor {doctor_id} name to '{doctor.get('first_name')} {doctor.get('last_name')}'")

        # ✅ Auto-register patient if not known
        if patient_id and patient_id not in self.patients:
            self.patients[patient_id] = {
                "id":           patient_id,
                "first_name":   patient_first_name or "",
                "last_name":    patient_last_name or "",
                "phone":        "",
                "email":        "",
                "registered_at": datetime.datetime.now().isoformat(),
            }
            self._save_patients()
            logger.info(f"⚠️ Auto-registered unknown patient: {patient_id} as '{patient_first_name or ''} {patient_last_name or ''}'")
        else:
            # Update patient name if provided and different from current
            patient = self.patients[patient_id]
            needs_update = False
            
            if patient_first_name and patient_first_name != patient.get('first_name'):
                patient['first_name'] = patient_first_name
                needs_update = True
            
            if patient_last_name and patient_last_name != patient.get('last_name'):
                patient['last_name'] = patient_last_name
                needs_update = True
            
            if needs_update:
                self._save_patients()
                logger.info(f"✅ Updated patient {patient_id} name to '{patient.get('first_name')} {patient.get('last_name')}'")


        # Check slot availability
        available = self.get_available_slots(doctor_id, date)
        if time not in available:
            return {'success': False, 'error': f'Créneau {time} non disponible pour le {date}. Créneaux disponibles: {available[:5]}'}

        now = datetime.datetime.now().isoformat()
        
        # Get patient and doctor details for display
        patient = self.patients.get(patient_id, {})
        doctor = self.doctors.get(doctor_id, {})
        patient_name = f"{patient.get('first_name', '')} {patient.get('last_name', '')}".strip() or 'Unknown Patient'
        doctor_name = f"{doctor.get('first_name', '')} {doctor.get('last_name', '')}".strip() or 'Unknown Doctor'
        
        logger.info(f"📝 Creating appointment: Doctor='{doctor_name}' (first='{doctor.get('first_name')}', last='{doctor.get('last_name')}'), Patient='{patient_name}'")
        
        apt = {
            'id':               uuid.uuid4().hex[:8],
            'patient_id':       patient_id,
            'doctor_id':        doctor_id,
            'patient_name':     patient_name,
            'doctor_name':      doctor_name,
            'date':             date,
            'time':             time,
            'duration_minutes': 30,
            'status':           AppointmentStatus.CONFIRMED.value,
            'reason':           reason,
            'notes':            notes,
            'method':           method,
            'contact_mode':     contact_mode,
            'share_data':       share_data,
            'reminder_sent':    False,
            'reminder_type':    reminder_type.value if isinstance(reminder_type, ReminderType) else reminder_type,
            'created_at':       now,
            'updated_at':       now,
        }
        self.appointments[apt['id']] = apt
        self._save_appointments()

        # Send confirmation if patient has contact info
        if patient.get('phone') or patient.get('email'):
            self._send_confirmation(apt)

        logger.info(f"✅ RDV {apt['id']} : {date} {time} ({doctor_name}) — patient {patient_id}")
        # Return appointment directly for consistency with get endpoints
        return apt

    def cancel_appointment(self, appointment_id: str, reason: str = None) -> Dict:
        apt = self.appointments.get(appointment_id)
        if not apt:
            return {'success': False, 'error': 'Rendez-vous non trouvé'}
        apt['status']              = AppointmentStatus.CANCELLED.value
        apt['cancellation_reason'] = reason
        apt['updated_at']          = datetime.datetime.now().isoformat()
        self._save_appointments()
        patient = self.patients.get(apt['patient_id'], {})
        if patient.get('phone'):
            msg = (
                f"❌ RENDEZ-VOUS ANNULÉ\n\n"
                f"Votre rendez-vous du {apt['date']} à {apt['time']} a été annulé."
                + (f"\nMotif : {reason}" if reason else "")
            )
            self.sms_service.send_sms(patient['phone'], msg)
        return {'success': True, 'message': 'Rendez-vous annulé'}

    def confirm_appointment(self, appointment_id: str) -> Dict:
        apt = self.appointments.get(appointment_id)
        if not apt:
            return {'success': False, 'error': 'Rendez-vous non trouvé'}
        apt['status']     = AppointmentStatus.CONFIRMED.value
        apt['updated_at'] = datetime.datetime.now().isoformat()
        self._save_appointments()
        return apt

    def get_patient_appointments(self, patient_id: str) -> List[Dict]:
        apts = [a for a in self.appointments.values() if a['patient_id'] == patient_id]
        sorted_apts = sorted(apts, key=lambda x: f"{x['date']} {x['time']}")
        # Enrich with doctor_name
        for apt in sorted_apts:
            doctor = self.doctors.get(apt.get('doctor_id'), {})
            apt['doctor_name'] = f"{doctor.get('first_name', '')} {doctor.get('last_name', '')}".strip() or 'Unknown Doctor'
        return sorted_apts

    def get_doctor_appointments(self, doctor_id: str) -> List[Dict]:
        apts = [a for a in self.appointments.values() if a['doctor_id'] == doctor_id]
        sorted_apts = sorted(apts, key=lambda x: f"{x['date']} {x['time']}")
        # Enrich with patient information without modifying stored data
        enriched_apts = []
        for apt in sorted_apts:
            patient = self.patients.get(apt.get('patient_id'), {})
            patient_first = patient.get('first_name', '').strip()
            patient_last = patient.get('last_name', '').strip()
            patient_full_name = f"{patient_first} {patient_last}".strip() or 'Unknown Patient'
            
            # Create enriched copy
            enriched = dict(apt)
            enriched['patient_first_name'] = patient_first
            enriched['patient_last_name'] = patient_last
            enriched['patient_name'] = patient_full_name
            enriched_apts.append(enriched)
        return enriched_apts

    # ── Notifications ─────────────────────────────────────────

    def _send_confirmation(self, apt: Dict):
        patient = self.patients.get(apt['patient_id'], {})
        if not patient:
            return
        deep_link = f"medicalapp://appointments/{apt['id']}"
        msg = (
            f"✅ CONFIRMATION RENDEZ-VOUS\n\n"
            f"Patient : {patient.get('first_name', '')} {patient.get('last_name', '')}\n"
            f"Date    : {apt['date']}\n"
            f"Heure   : {apt['time']}\n"
            f"Durée   : {apt['duration_minutes']} min\n\n"
            f"Voir dans l'app : {deep_link}"
        )
        rt = apt.get('reminder_type', ReminderType.BOTH.value)
        if rt in (ReminderType.SMS.value, ReminderType.BOTH.value) and patient.get('phone'):
            self.sms_service.send_sms(patient['phone'], msg)
        if rt in (ReminderType.EMAIL.value, ReminderType.BOTH.value) and patient.get('email'):
            self.email_service.send_email(patient['email'], f"Confirmation rendez-vous {apt['date']}", msg)

    def _send_reminder(self, apt: Dict):
        patient = self.patients.get(apt['patient_id'], {})
        if not patient.get('phone') and not patient.get('email'):
            return
        deep_link = f"medicalapp://appointments/{apt['id']}/cancel"
        msg = (
            f"🔔 RAPPEL — RENDEZ-VOUS DEMAIN\n\n"
            f"Date  : {apt['date']}\n"
            f"Heure : {apt['time']}\n\n"
            f"Merci d'arriver 10 minutes avant.\n"
            f"Annuler via l'app : {deep_link}"
        )
        rt = apt.get('reminder_type', ReminderType.BOTH.value)
        if rt in (ReminderType.SMS.value, ReminderType.BOTH.value) and patient.get('phone'):
            self.sms_service.send_sms(patient['phone'], msg)
        if rt in (ReminderType.EMAIL.value, ReminderType.BOTH.value) and patient.get('email'):
            self.email_service.send_email(patient['email'], f"Rappel rendez-vous {apt['date']}", msg)

    def _reminder_worker(self):
        while not self._stop_event.is_set():
            try:
                now = datetime.datetime.now()
                for apt in list(self.appointments.values()):
                    if apt.get('reminder_sent'):
                        continue
                    if apt['status'] != AppointmentStatus.CONFIRMED.value:
                        continue
                    try:
                        apt_dt     = datetime.datetime.strptime(f"{apt['date']} {apt['time']}", '%Y-%m-%d %H:%M')
                        hours_left = (apt_dt - now).total_seconds() / 3600
                        if 23.5 <= hours_left <= 24.5:
                            self._send_reminder(apt)
                            apt['reminder_sent'] = True
                            self._save_appointments()
                    except ValueError:
                        pass
            except Exception as e:
                logger.error("❌ Reminder worker error : %s", e)
            self._stop_event.wait(timeout=3600)

    def stop(self):
        self._stop_event.set()


# ══════════════════════════════════════════════════════════════
# REQUEST HANDLER
# ══════════════════════════════════════════════════════════════

async def handle_request(agent: AppointmentAgent,
                          capability: str, data: Dict) -> Dict:
    try:
        # ✅ RETRIEVAL OPERATIONS — No need for message parsing
        if capability == "appointment.get_by_patient":
            patient_id = data.get("user_id") or data.get("patient_id")
            appointments = agent.get_patient_appointments(patient_id)
            return {
                "success": True,
                "appointments": appointments,
                "count": len(appointments),
                "message": f"Found {len(appointments)} appointment(s) for patient {patient_id}"
            }
        
        if capability == "appointment.get_by_doctor":
            doctor_id = data.get("doctor_id")
            appointments = agent.get_doctor_appointments(doctor_id)
            return {
                "success": True,
                "appointments": appointments,
                "count": len(appointments),
                "message": f"Found {len(appointments)} appointment(s) for doctor {doctor_id}"
            }
        
        if capability == "appointment.available_slots":
            doctor_id = data.get("doctor_id")
            date = data.get("date")
            slots = agent.get_available_slots(doctor_id, date)
            return {
                "success": True,
                "slots": slots,
                "count": len(slots),
                "doctor_id": doctor_id,
                "date": date,
                "message": f"Found {len(slots)} available slot(s) on {date}"
            }
        
        # ✅ ACTION OPERATIONS — May need message parsing
        if capability == "appointment.create":
            # If message is provided and structured data is missing, parse the message
            if "message" in data and not data.get("doctor_id"):
                logger.info("📝 Parsing appointment from natural language message: %s", data.get("message", "")[:80])
                parsed = agent.parse_appointment_request(
                    message=data.get("message", ""),
                    user_id=data.get("user_id") or data.get("patient_id")
                )
                # Use parsed data, but keep any explicitly provided data
                data = {**parsed, **{k: v for k, v in data.items() if v is not None}}
            
            return agent.book_appointment(
                patient_id         = data.get("patient_id") or data.get("user_id"),
                doctor_id          = data.get("doctor_id"),
                doctor_first_name  = data.get("doctor_first_name"),
                doctor_last_name   = data.get("doctor_last_name"),
                date               = data.get("date"),
                time               = data.get("time"),
                reason             = data.get("reason"),
                notes              = data.get("notes"),
                method             = data.get("method"),
                contact_mode       = data.get("contact_mode"),
                share_data         = data.get("share_data", False),
                reminder_type      = ReminderType(data.get("reminder_type", "both")),
            )

        if capability == "appointment.cancel":
            appointment_id = data.get("appointment_id")
            reason = data.get("reason", "Patient request")
            return agent.cancel_appointment(
                appointment_id = appointment_id,
                reason         = reason,
            )

        if capability == "appointment.confirm":
            appointment_id = data.get("appointment_id")
            return agent.confirm_appointment(appointment_id=appointment_id)

        if capability == "appointment.register_doctor":
            return agent.register_doctor(data)

        if capability == "appointment.register_patient":
            return agent.register_patient(data)

        return {"success": False, "error": f"Capability inconnue: {capability}"}

    except Exception as e:
        logger.error("❌ Handler error [%s]: %s", capability, e)
        return {"success": False, "error": str(e)}


# ══════════════════════════════════════════════════════════════
# WEBSOCKET LOOP
# ══════════════════════════════════════════════════════════════

async def run():
    agent = AppointmentAgent()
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
                        "description":  "Agent de gestion des rendez-vous médicaux",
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
                        correlation_id = msg.get("correlation_id")
                        payload        = msg.get("payload", {})
                        capability     = payload.get("capability", "")
                        data           = payload.get("data", {})

                        logger.info("📨 Request: %s", capability)
                        result = await handle_request(agent, capability, data)

                        await ws.send(json.dumps({
                            "type":           "response",
                            "correlation_id": correlation_id,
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