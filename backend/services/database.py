"""
backend/services/database.py
Couche d'accès aux données — SQLite via aiosqlite.
"""

import json
import logging
import uuid
import aiosqlite
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List

from ..config import settings

logger = logging.getLogger(__name__)

DB_PATH = settings.DATABASE_URL.replace("sqlite:///", "")


class Database:

    def _connect(self):
        """timeout=30 : attend 30s si la DB est verrouillée (multi-process SQLite)."""
        return aiosqlite.connect(DB_PATH, timeout=30)

    # ══════════════════════════════════════════════════════
    # INITIALISATION
    # ══════════════════════════════════════════════════════

    async def init_tables(self):
        """Crée les tables si elles n'existent pas (idempotent)."""
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("PRAGMA journal_mode=WAL")
            await conn.execute("PRAGMA busy_timeout=30000")
            await conn.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id            TEXT PRIMARY KEY,
                    email         TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    role          TEXT NOT NULL,
                    status        TEXT DEFAULT 'active',
                    first_name    TEXT,
                    last_name     TEXT,
                    phone         TEXT,
                    avatar        TEXT,
                    created_at    TEXT
                );

                CREATE TABLE IF NOT EXISTS doctor_requests (
                    id             TEXT PRIMARY KEY,
                    status         TEXT DEFAULT 'pending',
                    email          TEXT NOT NULL,
                    password_hash  TEXT NOT NULL,
                    first_name     TEXT,
                    last_name      TEXT,
                    phone          TEXT,
                    specialty      TEXT,
                    license_number TEXT,
                    clinic_address TEXT,
                    description    TEXT,
                    extra_data     TEXT,
                    message        TEXT,
                    reviewed_by    TEXT,
                    reviewed_at    TEXT,
                    user_id        TEXT,
                    created_at     TEXT
                );

                CREATE TABLE IF NOT EXISTS revoked_tokens (
                    token      TEXT PRIMARY KEY,
                    revoked_at TEXT
                );

                CREATE TABLE IF NOT EXISTS reset_tokens (
                    token      TEXT PRIMARY KEY,
                    email      TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS push_tokens (
                    user_id    TEXT NOT NULL,
                    token      TEXT NOT NULL,
                    platform   TEXT,
                    created_at TEXT,
                    PRIMARY KEY (user_id, token)
                );
            """)
            await conn.commit()

        # Migration: add extra_data column if DB already existed without it
        async with self._connect() as conn:
            try:
                await conn.execute(
                    "ALTER TABLE doctor_requests ADD COLUMN extra_data TEXT"
                )
                await conn.commit()
                logger.info("✅ Migration: extra_data column ajoutée")
            except Exception:
                pass

        logger.info("✅ Tables DB initialisées")

    # ══════════════════════════════════════════════════════
    # UTILISATEURS
    # ══════════════════════════════════════════════════════

    async def user_exists(self, email: str) -> bool:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute("SELECT 1 FROM users WHERE email=?", (email,))
            return await cur.fetchone() is not None

    async def get_user_by_email(self, email: str) -> Optional[Dict]:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute("SELECT * FROM users WHERE email=?", (email,))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def get_user_by_id(self, user_id: str) -> Optional[Dict]:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute("SELECT * FROM users WHERE id=?", (user_id,))
            row = await cur.fetchone()
            return dict(row) if row else None

    async def save_user(self, user: Dict) -> None:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("""
                INSERT INTO users
                    (id, email, password_hash, role, status, first_name, last_name, phone, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                user["id"], user["email"], user["password_hash"],
                user["role"], user.get("status", "active"),
                user.get("first_name"), user.get("last_name"),
                user.get("phone"), user.get("created_at", datetime.utcnow().isoformat()),
            ))
            await conn.commit()

    async def update_user_password(self, email: str, password_hash: str) -> None:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute(
                "UPDATE users SET password_hash=? WHERE email=?", (password_hash, email)
            )
            await conn.commit()

    async def search_users(self, query: str, role: str = None) -> List[Dict]:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            q = f"%{query}%"
            if role:
                cur = await conn.execute(
                    "SELECT * FROM users WHERE role=? AND (first_name LIKE ? OR last_name LIKE ? OR email LIKE ?)",
                    (role, q, q, q),
                )
            else:
                cur = await conn.execute(
                    "SELECT * FROM users WHERE first_name LIKE ? OR last_name LIKE ? OR email LIKE ?",
                    (q, q, q),
                )
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def update_user_status(self, user_id: str, status: str) -> None:
        """Updates the status of a user (active | suspended | pending)."""
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute(
                "UPDATE users SET status=? WHERE id=?",
                (status, user_id),
            )
            await conn.commit()
        logger.info("✅ User status updated : %s → %s", user_id, status)

    # ══════════════════════════════════════════════════════
    # DOCTOR REQUESTS
    # ══════════════════════════════════════════════════════

    async def save_doctor_request(self, request: Dict) -> None:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("""
                INSERT INTO doctor_requests
                    (id, status, email, password_hash, first_name, last_name, phone,
                     specialty, license_number, clinic_address, description, extra_data, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                request["id"], request["status"], request["email"],
                request["password_hash"], request["first_name"], request["last_name"],
                request["phone"], request["specialty"], request["license_number"],
                request["clinic_address"], request.get("description", ""),
                request.get("extra_data"),
                request.get("created_at", datetime.utcnow().isoformat()),
            ))
            await conn.commit()

    async def get_doctor_request(self, request_id: str) -> Optional[Dict]:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT * FROM doctor_requests WHERE id=?", (request_id,)
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    async def get_doctor_requests(self, status: str = None) -> List[Dict]:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            if status:
                cur = await conn.execute(
                    "SELECT * FROM doctor_requests WHERE status=? ORDER BY created_at DESC",
                    (status,),
                )
            else:
                cur = await conn.execute(
                    "SELECT * FROM doctor_requests ORDER BY created_at DESC"
                )
            rows = await cur.fetchall()
            return [dict(r) for r in rows]

    async def update_doctor_request(self, request_id: str, updates: Dict) -> None:
        sets = ", ".join(f"{k}=?" for k in updates)
        vals = list(updates.values()) + [request_id]
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute(
                f"UPDATE doctor_requests SET {sets} WHERE id=?", vals
            )
            await conn.commit()

    # ══════════════════════════════════════════════════════
    # TOKENS
    # ══════════════════════════════════════════════════════

    async def revoke_token(self, token: str) -> None:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute(
                "INSERT OR IGNORE INTO revoked_tokens (token, revoked_at) VALUES (?, ?)",
                (token, datetime.utcnow().isoformat()),
            )
            await conn.commit()

    async def is_token_revoked(self, token: str) -> bool:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT 1 FROM revoked_tokens WHERE token=?", (token,)
            )
            return await cur.fetchone() is not None

    async def save_reset_token(self, email: str, token: str,
                              expires_in_minutes: int = 60) -> None:
        expires_at = (datetime.utcnow() + timedelta(minutes=expires_in_minutes)).isoformat()
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute(
                "INSERT OR REPLACE INTO reset_tokens (token, email, expires_at) VALUES (?, ?, ?)",
                (token, email, expires_at),
            )
            await conn.commit()

    async def get_email_by_reset_token(self, token: str) -> Optional[str]:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT email, expires_at FROM reset_tokens WHERE token=?", (token,)
            )
            row = await cur.fetchone()
            if not row:
                return None
            if datetime.fromisoformat(row["expires_at"]) < datetime.utcnow():
                await conn.execute("DELETE FROM reset_tokens WHERE token=?", (token,))
                await conn.commit()
                return None
            return row["email"]

    async def delete_reset_token(self, token: str) -> None:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute("DELETE FROM reset_tokens WHERE token=?", (token,))
            await conn.commit()

    # ══════════════════════════════════════════════════════
    # PUSH TOKENS
    # ══════════════════════════════════════════════════════

    async def save_push_token(self, user_id: str, token: str, platform: str) -> None:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            await conn.execute(
                "INSERT OR REPLACE INTO push_tokens (user_id, token, platform, created_at) VALUES (?, ?, ?, ?)",
                (user_id, token, platform, datetime.utcnow().isoformat()),
            )
            await conn.commit()

    async def get_push_tokens(self, user_id: str) -> List[str]:
        async with self._connect() as conn:
            conn.row_factory = aiosqlite.Row
            cur = await conn.execute(
                "SELECT token FROM push_tokens WHERE user_id=?", (user_id,)
            )
            rows = await cur.fetchall()
            return [r["token"] for r in rows]


db = Database()