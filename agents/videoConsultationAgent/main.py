"""
video_consultation_agent.py - Backend uniquement
Version mobile — HTML supprimé, logique métier conservée
"""

import os, json, uuid, datetime, hashlib, hmac
import base64, logging, threading, time
from typing import Dict, List, Optional
from enum import Enum

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ConsultationStatus(Enum):
    SCHEDULED  = "programmée"
    ACTIVE     = "en_cours"
    COMPLETED  = "terminée"
    CANCELLED  = "annulée"
    MISSED     = "manquée"


class ParticipantRole(Enum):
    DOCTOR  = "médecin"
    PATIENT = "patient"
    GUEST   = "invité"


class WebRTCServer:
    def __init__(self, config: Dict = None):
        self.config = config or {}
        self.simulated = True
        logger.info("✅ Serveur WebRTC initialisé")

    def create_room(self, room_id: str, pin_code: str = None) -> Dict:
        return {
            'room_id': room_id,
            'url': f"https://consultation.medical.tn/room/{room_id}",
            'pin': pin_code or str(uuid.uuid4())[:6],
            'created': datetime.datetime.now().isoformat(),
            'max_participants': 4,
        }

    def generate_token(self, room_id: str, user_id: str, role: str) -> str:
        header  = base64.b64encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode()).decode()
        payload = base64.b64encode(json.dumps({
            "room": room_id,
            "user": user_id,
            "role": role,
            "exp": (datetime.datetime.now() + datetime.timedelta(hours=2)).timestamp()
        }).encode()).decode()

        # ✅ Fix : hmac.new → hmac.HMAC
        mac = hmac.HMAC(
            b"secret_key",
            f"{header}.{payload}".encode(),
            hashlib.sha256
        )
        sig = base64.b64encode(mac.digest()).decode()
        return f"{header}.{payload}.{sig}"

    def validate_token(self, token: str) -> Optional[Dict]:
        try:
            parts = token.split('.')
            if len(parts) != 3:
                return None
            payload = json.loads(base64.b64decode(parts[1]).decode())
            if payload['exp'] < datetime.datetime.now().timestamp():
                return None
            return payload
        except Exception:
            return None


class VideoConsultationAgent:
    def __init__(self, data_file: str = "video_consultations.json", webrtc_config: Dict = None):
        self.data_file = data_file
        self.consultations = self._load_data()
        self.webrtc = WebRTCServer(config=webrtc_config or {})
        self.appointment_agent = None

        threading.Thread(target=self._monitor_consultations, daemon=True).start()
        logger.info("✅ Agent consultation vidéo initialisé")

    def _load_data(self) -> list:
        if os.path.exists(self.data_file):
            try:
                with open(self.data_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception:
                return []
        return []

    def _save_data(self):
        with open(self.data_file, 'w', encoding='utf-8') as f:
            json.dump(self.consultations, f, indent=2, ensure_ascii=False)

    def link_appointment_agent(self, agent):
        self.appointment_agent = agent

    def schedule_consultation(self, appointment_id, doctor_id, patient_id,
                               scheduled_time, duration_minutes=30) -> Dict:
        if not self._is_slot_available(doctor_id, scheduled_time):
            return {'success': False, 'error': 'Créneau non disponible'}

        room_id = f"room_{uuid.uuid4().hex[:12]}"
        pin     = str(uuid.uuid4())[:6]
        room    = self.webrtc.create_room(room_id, pin)

        consultation = {
            'id': uuid.uuid4().hex[:8],
            'appointment_id': appointment_id,
            'doctor_id': doctor_id,
            'patient_id': patient_id,
            'scheduled_time': scheduled_time,
            'duration_minutes': duration_minutes,
            'status': ConsultationStatus.SCHEDULED.value,
            'room_id': room_id,
            'room_pin': pin,
            'room_url': room.get('url'),
            'doctor_token': self.webrtc.generate_token(room_id, doctor_id, 'doctor'),
            'patient_token': self.webrtc.generate_token(room_id, patient_id, 'patient'),
            'started_at': None,
            'ended_at': None,
            'recording_consent': False,
            'reminder_sent': False,
            'created_at': datetime.datetime.now().isoformat(),
        }

        self.consultations.append(consultation)
        self._save_data()
        logger.info(f"📅 Consultation programmée: {consultation['id']}")
        return {'success': True, 'consultation': consultation}

    def _is_slot_available(self, doctor_id: str, scheduled_time: str) -> bool:
        scheduled = datetime.datetime.fromisoformat(scheduled_time)
        for c in self.consultations:
            if c['doctor_id'] != doctor_id:
                continue
            if c['status'] in [ConsultationStatus.CANCELLED.value, ConsultationStatus.COMPLETED.value]:
                continue
            diff = abs((datetime.datetime.fromisoformat(c['scheduled_time']) - scheduled).total_seconds())
            if diff < c['duration_minutes'] * 60:
                return False
        return True

    def start_consultation(self, consultation_id: str, user_token: str) -> Dict:
        payload = self.webrtc.validate_token(user_token)
        if not payload:
            return {'success': False, 'error': 'Token invalide'}

        cons = self._find(consultation_id)
        if not cons:
            return {'success': False, 'error': 'Consultation non trouvée'}

        scheduled   = datetime.datetime.fromisoformat(cons['scheduled_time'])
        now         = datetime.datetime.now()
        early_limit = scheduled - datetime.timedelta(minutes=15)
        late_limit  = scheduled + datetime.timedelta(minutes=30)

        if now < early_limit:
            return {'success': False, 'error': 'Pas encore disponible',
                    'available_at': scheduled.isoformat()}
        if now > late_limit:
            cons['status'] = ConsultationStatus.MISSED.value
            self._save_data()
            return {'success': False, 'error': 'Consultation expirée'}

        cons['status']     = ConsultationStatus.ACTIVE.value
        cons['started_at'] = now.isoformat()
        self._save_data()

        return {
            'success': True,
            'room_url': cons['room_url'],
            'room_pin': cons['room_pin'],
            'role': payload.get('role'),
            'duration': cons['duration_minutes'],
            # Le mobile utilisera ces infos pour initialiser react-native-webrtc
            'webrtc_config': {
                'iceServers': [
                    {'urls': 'stun:stun.l.google.com:19302'},
                ]
            }
        }

    def end_consultation(self, consultation_id: str) -> Dict:
        cons = self._find(consultation_id)
        if not cons:
            return {'success': False, 'error': 'Non trouvée'}
        cons['status']   = ConsultationStatus.COMPLETED.value
        cons['ended_at'] = datetime.datetime.now().isoformat()
        self._save_data()
        return {'success': True}

    def add_notes(self, consultation_id: str, notes: str) -> Dict:
        cons = self._find(consultation_id)
        if not cons:
            return {'success': False, 'error': 'Non trouvée'}
        cons['notes'] = notes
        self._save_data()
        return {'success': True}

    def set_recording_consent(self, consultation_id: str, consent: bool) -> Dict:
        cons = self._find(consultation_id)
        if not cons:
            return {'success': False, 'error': 'Non trouvée'}
        cons['recording_consent'] = consent
        self._save_data()
        return {'success': True}

    def get_patient_consultations(self, patient_id: str) -> List[Dict]:
        return sorted(
            [c for c in self.consultations if c['patient_id'] == patient_id],
            key=lambda x: x['scheduled_time'], reverse=True
        )

    def get_doctor_consultations(self, doctor_id: str) -> List[Dict]:
        return sorted(
            [c for c in self.consultations if c['doctor_id'] == doctor_id],
            key=lambda x: x['scheduled_time']
        )

    def get_upcoming_consultations(self, hours: int = 24) -> List[Dict]:
        now   = datetime.datetime.now()
        limit = now + datetime.timedelta(hours=hours)
        return [
            c for c in self.consultations
            if c['status'] == ConsultationStatus.SCHEDULED.value
            and now <= datetime.datetime.fromisoformat(c['scheduled_time']) <= limit
        ]

    def generate_invite_link(self, consultation_id: str, role: str) -> Optional[str]:
        cons = self._find(consultation_id)
        if cons:
            token = cons.get(f'{role}_token')
            if token:
                return f"https://consultation.medical.tn/join?token={token}"
        return None

    def _find(self, consultation_id: str) -> Optional[Dict]:
        return next((c for c in self.consultations if c['id'] == consultation_id), None)

    def _monitor_consultations(self):
        while True:
            try:
                now = datetime.datetime.now()
                for c in self.consultations:
                    if c['status'] != ConsultationStatus.SCHEDULED.value:
                        continue
                    scheduled = datetime.datetime.fromisoformat(c['scheduled_time'])
                    if now > scheduled + datetime.timedelta(minutes=30):
                        c['status'] = ConsultationStatus.MISSED.value
                        self._save_data()
                    elif not c.get('reminder_sent') and scheduled - datetime.timedelta(minutes=15) <= now < scheduled:
                        logger.info(f"🔔 Rappel: consultation {c['id']}")
                        c['reminder_sent'] = True
                        self._save_data()
                time.sleep(60)
            except Exception as e:
                logger.error(f"Monitor error: {e}")
                time.sleep(60)
