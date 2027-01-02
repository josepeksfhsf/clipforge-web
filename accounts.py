"""Persistent account, session, job-ownership and credit primitives.

This module is intentionally not wired into HTTP routes yet. Route integration must
make authentication mandatory before these primitives can protect customer data.
Only Python's standard library is required.
"""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
import hmac
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
_MAX_EMAIL_LENGTH = 254
_PBKDF2_ROUNDS = 310_000


class InsufficientCredits(Exception):
    """Raised when an account cannot cover a debit."""


class AccountStore:
    def __init__(self, database_path: str | os.PathLike, session_ttl: int = 60 * 60 * 24 * 7):
        self.path = str(database_path)
        if self.path == ":memory:":
            raise ValueError("A persistent database path is required.")
        self.session_ttl = max(60, int(session_ttl))
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    password_salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    credits INTEGER NOT NULL DEFAULT 0 CHECK (credits >= 0),
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id);
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    created_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS jobs_owner_idx ON jobs(owner_id);
                CREATE TABLE IF NOT EXISTS credit_ledger (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    idempotency_key TEXT NOT NULL,
                    delta INTEGER NOT NULL CHECK (delta < 0),
                    created_at INTEGER NOT NULL,
                    UNIQUE(user_id, idempotency_key)
                );
            """)
        # Account databases contain password verifiers, session hashes and credit history.
        # Restrict the file to this process owner on POSIX hosts (e.g. Render/Docker).
        if os.name == "posix":
            os.chmod(self.path, 0o600)

    @contextmanager
    def _connect(self):
        """Yield a configured SQLite connection and always close it afterwards.

        sqlite3.Connection's context manager commits or rolls back transactions but
        does not close the connection. AccountStore opens short-lived connections for
        each operation, so leaving them open leaks file descriptors under sustained use.
        """
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _password_hash(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)

    def register(self, email: str, password: str) -> str:
        email = email.strip().casefold() if isinstance(email, str) else ""
        if len(email) > _MAX_EMAIL_LENGTH or not _EMAIL.fullmatch(email):
            raise ValueError("Invalid email address.")
        if not isinstance(password, str) or len(password) < 12 or len(password) > 256:
            raise ValueError("Password must contain between 12 and 256 characters.")
        user_id = secrets.token_hex(16)
        salt = secrets.token_bytes(16)
        digest = self._password_hash(password, salt)
        with self._connect() as db:
            try:
                db.execute("INSERT INTO users(id,email,password_salt,password_hash,created_at) VALUES(?,?,?,?,?)",
                           (user_id, email, salt, digest, int(time.time())))
            except sqlite3.IntegrityError:
                raise ValueError("Account already exists.") from None
        return user_id

    def authenticate(self, email: str, password: str) -> str | None:
        # Match registration's upper bound before PBKDF2. Hashing attacker-controlled
        # multi-megabyte passwords would otherwise consume CPU on every login attempt.
        if not isinstance(password, str) or len(password) > 256:
            return None
        email = email.strip().casefold() if isinstance(email, str) else ""
        if len(email) > _MAX_EMAIL_LENGTH or not _EMAIL.fullmatch(email):
            return None
        with self._connect() as db:
            row = db.execute("SELECT id,password_salt,password_hash FROM users WHERE email=?", (email,)).fetchone()
        # Perform a PBKDF2 operation for unknown users too, reducing account-enumeration timing differences.
        salt = row["password_salt"] if row else bytes(16)
        actual = self._password_hash(password if isinstance(password, str) else "", salt)
        expected = row["password_hash"] if row else bytes(len(actual))
        if row and hmac.compare_digest(actual, expected):
            return str(row["id"])
        return None

    def create_session(self, user_id: str, now: int | None = None) -> str:
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
        current = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            exists = db.execute("SELECT 1 FROM users WHERE id=?", (user_id,)).fetchone()
            if not exists:
                raise ValueError("Unknown account.")
            db.execute("INSERT INTO sessions(token_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                       (token_hash, user_id, current + self.session_ttl, current))
        return token

    def resolve_session(self, token: str, now: int | None = None) -> str | None:
        if not isinstance(token, str) or not token or len(token) > 256 or not token.isascii():
            return None
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        current = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            row = db.execute("SELECT user_id,expires_at FROM sessions WHERE token_hash=?", (digest,)).fetchone()
            if not row:
                return None
            if int(row["expires_at"]) <= current:
                db.execute("DELETE FROM sessions WHERE token_hash=?", (digest,))
                return None
            return str(row["user_id"])

    def revoke_session(self, token: str) -> None:
        # Match resolve_session's input bound before hashing untrusted token material.
        if not isinstance(token, str) or not token or len(token) > 256 or not token.isascii():
            return
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (digest,))

    def create_job(self, job_id: str, owner_id: str, now: int | None = None) -> None:
        if not isinstance(job_id, str) or not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("Invalid job id.")
        current = int(time.time()) if now is None else int(now)
        with self._connect() as db:
            db.execute("INSERT INTO jobs(id,owner_id,created_at) VALUES(?,?,?)", (job_id, owner_id, current))

    def owns_job(self, job_id: str, owner_id: str) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT 1 FROM jobs WHERE id=? AND owner_id=?", (job_id, owner_id)).fetchone()
        return row is not None

    def balance(self, user_id: str) -> int:
        with self._connect() as db:
            row = db.execute("SELECT credits FROM users WHERE id=?", (user_id,)).fetchone()
        if not row:
            raise ValueError("Unknown account.")
        return int(row["credits"])

    def debit_credits(self, user_id: str, amount: int, idempotency_key: str) -> int:
        if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
            raise ValueError("Credit debit must be a positive integer.")
        if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 128:
            raise ValueError("A valid idempotency key is required.")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT credits FROM users WHERE id=?", (user_id,)).fetchone()
            if not row:
                db.rollback()
                raise ValueError("Unknown account.")
            prior = db.execute("SELECT delta FROM credit_ledger WHERE user_id=? AND idempotency_key=?",
                               (user_id, idempotency_key)).fetchone()
            if prior:
                if int(prior["delta"]) != -amount:
                    db.rollback()
                    raise ValueError("Idempotency key was already used with a different amount.")
                db.commit()
                return int(row["credits"])
            balance = int(row["credits"])
            if balance < amount:
                db.rollback()
                raise InsufficientCredits("Insufficient credits.")
            db.execute("UPDATE users SET credits=credits-? WHERE id=?", (amount, user_id))
            db.execute("INSERT INTO credit_ledger(user_id,idempotency_key,delta,created_at) VALUES(?,?,?,?)",
                       (user_id, idempotency_key, -amount, int(time.time())))
            result = balance - amount
            db.commit()
            return result
