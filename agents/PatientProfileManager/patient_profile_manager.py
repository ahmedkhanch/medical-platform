"""
agents/patientAgent/patient_profile_manager.py
Gestionnaire de profils patients — persistance SQLite réelle.
"""

import json
import logging
import os
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

from dotenv import load_dotenv
load_dotenv()
_RAW_URL = os.getenv("DATABASE_URL", "sqlite:///./data/databases/medical.db")
DB_PATH  = _RAW_URL.replace("sqlite:///", "")


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# ══════════════════════════════════════════════════════════════
# INITIALISATION DES TABLES
# ══════════════════════════════════════════════════════════════

def init_patient_tables():
    with _connect() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS patients (
                id           TEXT PRIMARY KEY,
                user_id      TEXT UNIQUE,
                first_name   TEXT NOT NULL,
                last_name    TEXT NOT NULL,
                email        TEXT,
                phone        TEXT,
                birth_date   TEXT,
                gender       TEXT,
                address      TEXT,
                national_id  TEXT,
                created_at   TEXT,
                updated_at   TEXT
            );

            CREATE TABLE IF NOT EXISTS patient_allergies (
                id         TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                name       TEXT NOT NULL,
                severity   TEXT,
                notes      TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS patient_medications (
                id         TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                name       TEXT NOT NULL,
                dosage     TEXT,
                frequency  TEXT,
                start_date TEXT,
                end_date   TEXT,
                notes      TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS patient_chronic_diseases (
                id           TEXT PRIMARY KEY,
                patient_id   TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                name         TEXT NOT NULL,
                diagnosed_at TEXT,
                notes        TEXT,
                created_at   TEXT
            );

            CREATE TABLE IF NOT EXISTS patient_operations (
                id         TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                name       TEXT NOT NULL,
                date       TEXT,
                hospital   TEXT,
                surgeon    TEXT,
                notes      TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS patient_vaccinations (
                id         TEXT PRIMARY KEY,
                patient_id TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                vaccine    TEXT NOT NULL,
                date       TEXT,
                next_dose  TEXT,
                notes      TEXT,
                created_at TEXT
            );

            CREATE TABLE IF NOT EXISTS patient_health_measures (
                id          TEXT PRIMARY KEY,
                patient_id  TEXT NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
                type        TEXT NOT NULL,
                value       REAL,
                unit        TEXT,
                measured_at TEXT,
                notes       TEXT,
                created_at  TEXT
            );
        """)
        conn.commit()
    logger.info("✅ Tables patient initialisées (%s)", DB_PATH)


# ══════════════════════════════════════════════════════════════
# HELPERS
# ══════════════════════════════════════════════════════════════

def _now() -> str:
    return datetime.utcnow().isoformat()


def _age(birth_date_str: Optional[str]) -> Optional[int]:
    if not birth_date_str:
        return None
    try:
        bd    = date.fromisoformat(birth_date_str)
        today = date.today()
        return today.year - bd.year - ((today.month, today.day) < (bd.month, bd.day))
    except (ValueError, TypeError):
        return None


def _safe_json_loads(value) -> Any:
    """Safely parse JSON — returns value as-is if not valid JSON."""
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return value  # return as plain string if not JSON


def _medical_record(patient_id: str, conn: sqlite3.Connection) -> Dict:
    def rows(table: str, cols: List[str]) -> List[Dict]:
        cur = conn.execute(
            f"SELECT {', '.join(cols)} FROM {table} WHERE patient_id=? ORDER BY created_at",
            (patient_id,),
        )
        return [dict(r) for r in cur.fetchall()]

    return {
        "allergies": rows(
            "patient_allergies",
            ["id", "name", "severity", "notes", "created_at"],
        ),
        "medications": rows(
            "patient_medications",
            ["id", "name", "dosage", "frequency", "start_date", "end_date", "notes", "created_at"],
        ),
        "chronic_diseases": rows(
            "patient_chronic_diseases",
            ["id", "name", "diagnosed_at", "notes", "created_at"],
        ),
        "operations": rows(
            "patient_operations",
            ["id", "name", "date", "hospital", "surgeon", "notes", "created_at"],
        ),
        "vaccinations": rows(
            "patient_vaccinations",
            ["id", "vaccine", "date", "next_dose", "notes", "created_at"],
        ),
        "health_measures": rows(
            "patient_health_measures",
            ["id", "type", "value", "unit", "measured_at", "notes", "created_at"],
        ),
    }


def _format_patient(row: sqlite3.Row, conn: sqlite3.Connection) -> Dict:
    p = dict(row)
    return {
        "id":             p["id"],
        "first_name":     p["first_name"],
        "last_name":      p["last_name"],
        "full_name":      f"{p['first_name']} {p['last_name']}",
        "email":          p.get("email"),
        "phone":          p.get("phone"),
        "birth_date":     p.get("birth_date"),
        "gender":         p.get("gender"),
        "age":            _age(p.get("birth_date")),
        "address":        _safe_json_loads(p.get("address")),  # ✅ fixed crash
        "national_id":    p.get("national_id"),
        "created_at":     p.get("created_at"),
        "updated_at":     p.get("updated_at"),
        "medical_record": _medical_record(p["id"], conn),
    }


# ══════════════════════════════════════════════════════════════
# PATIENT PROFILE MANAGER
# ══════════════════════════════════════════════════════════════

class PatientProfileManager:

    def __init__(self):
        init_patient_tables()

    # ── HELPERS ───────────────────────────────────────────────

    def _resolve_patient_id(self, patient_id: str) -> Optional[str]:
        """Returns real patients.id from either patients.id or patients.user_id."""
        with _connect() as conn:
            cur = conn.execute("SELECT id FROM patients WHERE id=?", (patient_id,))
            row = cur.fetchone()
            if row:
                return row["id"]
            cur = conn.execute("SELECT id FROM patients WHERE user_id=?", (patient_id,))
            row = cur.fetchone()
            return row["id"] if row else None

    def _patient_exists(self, patient_id: str) -> bool:
        return self._resolve_patient_id(patient_id) is not None

    # ── CREATE ────────────────────────────────────────────────

    def create_profile(self,
                       first_name:  str,
                       last_name:   str,
                       email:       str,
                       phone:       str  = None,
                       birth_date:  str  = None,
                       gender:      str  = None,
                       user_id:     str  = None,
                       address:     Any  = None,
                       national_id: str  = None,
                       **_) -> Dict:
        patient_id = str(uuid.uuid4())
        now        = _now()

        with _connect() as conn:
            if user_id:
                cur = conn.execute("SELECT id FROM patients WHERE user_id=?", (user_id,))
                existing = cur.fetchone()
                if existing:
                    logger.warning("Profil déjà existant pour user_id=%s", user_id)
                    return self.get_profile(existing["id"])

            # Serialize address to JSON string if it's a dict
            address_str = json.dumps(address) if isinstance(address, dict) else address

            conn.execute(
                """
                INSERT INTO patients
                    (id, user_id, first_name, last_name, email, phone,
                     birth_date, gender, address, national_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (patient_id, user_id, first_name, last_name, email, phone,
                 birth_date, gender, address_str, national_id, now, now),
            )
            conn.commit()

            cur = conn.execute("SELECT * FROM patients WHERE id=?", (patient_id,))
            row = cur.fetchone()
            result = _format_patient(row, conn)

        logger.info("✅ Profil patient créé : %s (%s)", patient_id, email)
        return result

    # ── READ ──────────────────────────────────────────────────

    def get_profile(self, patient_id: str) -> Optional[Dict]:
        with _connect() as conn:
            cur = conn.execute("SELECT * FROM patients WHERE id=?", (patient_id,))
            row = cur.fetchone()
            if not row:
                cur = conn.execute("SELECT * FROM patients WHERE user_id=?", (patient_id,))
                row = cur.fetchone()
            if not row:
                logger.warning("Patient introuvable : %s", patient_id)
                return None
            return _format_patient(row, conn)

    def get_profile_by_user_id(self, user_id: str) -> Optional[Dict]:
        with _connect() as conn:
            cur = conn.execute("SELECT * FROM patients WHERE user_id=?", (user_id,))
            row = cur.fetchone()
            return _format_patient(row, conn) if row else None

    # ── UPDATE ────────────────────────────────────────────────

    def update_profile(self, patient_id: str, updates: Dict) -> Optional[Dict]:
        if not updates:
            logger.warning("update_profile appelé avec updates vide")
            return self.get_profile(patient_id)

        ALLOWED = {
            "first_name", "last_name", "email", "phone",
            "birth_date", "gender", "address", "national_id",
        }
        safe = {k: v for k, v in updates.items() if k in ALLOWED and v is not None}

        if not safe:
            logger.warning("update_profile : aucun champ valide dans %s", list(updates.keys()))
            return self.get_profile(patient_id)

        # Serialize address to JSON string if needed
        if "address" in safe and isinstance(safe["address"], dict):
            safe["address"] = json.dumps(safe["address"])

        safe["updated_at"] = _now()

        # Resolve real patient id (handles user_id from JWT)
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            logger.warning("Patient introuvable pour update : %s", patient_id)
            return None

        set_clause = ", ".join(f"{k}=?" for k in safe)
        values     = list(safe.values()) + [real_id]

        with _connect() as conn:
            cur = conn.execute(
                f"UPDATE patients SET {set_clause} WHERE id=?", values
            )
            if cur.rowcount == 0:
                logger.warning("Aucune ligne mise à jour : %s", patient_id)
                return None

            cur2   = conn.execute("SELECT * FROM patients WHERE id=?", (real_id,))
            row    = cur2.fetchone()
            result = _format_patient(row, conn)

        logger.info("✅ Profil mis à jour : %s", real_id)
        return result

    # ── SEARCH ────────────────────────────────────────────────

    def search_patients(self, query: str, limit: int = 20) -> Dict:
        if not query or not query.strip():
            return {"results": [], "count": 0}

        q = f"%{query.strip()}%"
        with _connect() as conn:
            cur = conn.execute(
                """
                SELECT id, first_name, last_name, email, phone
                FROM   patients
                WHERE  first_name LIKE ? OR last_name LIKE ? OR email LIKE ?
                ORDER  BY last_name, first_name
                LIMIT  ?
                """,
                (q, q, q, limit),
            )
            rows = cur.fetchall()

        return {
            "results": [
                {"id": r["id"], "full_name": f"{r['first_name']} {r['last_name']}",
                 "email": r["email"], "phone": r["phone"]}
                for r in rows
            ],
            "count": len(rows),
        }

    # ── MEDICAL RECORD — ALLERGIES ────────────────────────────

    def add_allergy(self, patient_id: str, allergy: Dict) -> Optional[Dict]:
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None

        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO patient_allergies (id, patient_id, name, severity, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), real_id,
                 allergy.get("name", ""),
                 allergy.get("severity"),
                 allergy.get("notes"),
                 _now()),
            )
            conn.commit()

        logger.info("✅ Allergie ajoutée pour %s : %s", real_id, allergy.get("name"))
        return self.get_profile(real_id)

    def remove_allergy(self, patient_id: str, allergy_id: str) -> Optional[Dict]:
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None
        with _connect() as conn:
            conn.execute(
                "DELETE FROM patient_allergies WHERE id=? AND patient_id=?",
                (allergy_id, real_id),
            )
            conn.commit()
        return self.get_profile(real_id)

    # ── MEDICAL RECORD — MEDICATIONS ─────────────────────────

    def add_treatment(self, patient_id: str, treatment: Dict) -> Optional[Dict]:
        """
        Accepts both naming conventions:
        - 'name' or 'medication_name'
        - 'start_date' or 'startDate'
        - 'end_date' or 'endDate'
        """
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None

        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO patient_medications
                    (id, patient_id, name, dosage, frequency, start_date, end_date, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), real_id,
                 treatment.get("name") or treatment.get("medication_name", ""),
                 treatment.get("dosage"),
                 treatment.get("frequency"),
                 treatment.get("start_date") or treatment.get("startDate"),
                 treatment.get("end_date") or treatment.get("endDate"),
                 treatment.get("notes"),
                 _now()),
            )
            conn.commit()

        logger.info("✅ Traitement ajouté pour %s : %s", real_id, treatment.get("name"))
        return self.get_profile(real_id)

    # ── MEDICAL RECORD — CHRONIC DISEASES ────────────────────

    def add_chronic_disease(self, patient_id: str, disease: Dict) -> Optional[Dict]:
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None

        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO patient_chronic_diseases
                    (id, patient_id, name, diagnosed_at, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), real_id,
                 disease.get("name", ""),
                 disease.get("diagnosed_at") or disease.get("diagnosedAt"),
                 disease.get("notes"),
                 _now()),
            )
            conn.commit()

        return self.get_profile(real_id)

    # ── MEDICAL RECORD — VACCINATIONS ────────────────────────

    def add_vaccination(self, patient_id: str, vaccination: Dict) -> Optional[Dict]:
        """
        Accepts both naming conventions:
        - 'vaccine' or 'vaccine_name' or 'name'
        - 'next_dose' or 'nextDose'
        """
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None

        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO patient_vaccinations
                    (id, patient_id, vaccine, date, next_dose, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), real_id,
                 vaccination.get("vaccine") or vaccination.get("vaccine_name") or vaccination.get("name", ""),
                 vaccination.get("date"),
                 vaccination.get("next_dose") or vaccination.get("nextDose"),
                 vaccination.get("notes"),
                 _now()),
            )
            conn.commit()

        return self.get_profile(real_id)

    # ── MEDICAL RECORD — HEALTH MEASURES ─────────────────────

    def add_health_measure(self, patient_id: str, measure: Dict) -> Optional[Dict]:
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None

        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO patient_health_measures
                    (id, patient_id, type, value, unit, measured_at, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), real_id,
                 measure.get("type", ""),
                 measure.get("value"),
                 measure.get("unit"),
                 measure.get("measured_at") or measure.get("measuredAt") or _now(),
                 measure.get("notes"),
                 _now()),
            )
            conn.commit()

        return self.get_profile(real_id)

    # ── MEDICAL RECORD — OPERATIONS ──────────────────────────

    def add_operation(self, patient_id: str, operation: Dict) -> Optional[Dict]:
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None

        with _connect() as conn:
            conn.execute(
                """
                INSERT INTO patient_operations
                    (id, patient_id, name, date, hospital, surgeon, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (str(uuid.uuid4()), real_id,
                 operation.get("name", ""),
                 operation.get("date"),
                 operation.get("hospital"),
                 operation.get("surgeon"),
                 operation.get("notes"),
                 _now()),
            )
            conn.commit()

        return self.get_profile(real_id)

    # ── SUMMARY ───────────────────────────────────────────────

    def get_medical_summary(self, patient_id: str) -> Optional[Dict]:
        real_id = self._resolve_patient_id(patient_id)
        if not real_id:
            return None
        with _connect() as conn:
            return _medical_record(real_id, conn)

    # ── VACCINATION ALERTS ────────────────────────────────────

    def get_vaccination_alerts(self, patient_id: str) -> Optional[Dict]:
        real_id = self._resolve_patient_id(patient_id)  # ✅ fixed — was using wrong id
        if not real_id:
            return None

        soon = (date.today() + timedelta(days=30)).isoformat()

        with _connect() as conn:
            cur = conn.execute(
                """
                SELECT id, vaccine, date, next_dose, notes
                FROM   patient_vaccinations
                WHERE  patient_id=?
                  AND  next_dose IS NOT NULL
                  AND  next_dose <= ?
                ORDER  BY next_dose
                """,
                (real_id, soon),
            )
            overdue = [dict(r) for r in cur.fetchall()]

        return {"alerts": overdue, "count": len(overdue)}