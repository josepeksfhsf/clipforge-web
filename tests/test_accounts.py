"""Regression tests for the persistent account foundation (no external services)."""
import sqlite3
import stat
from concurrent.futures import ThreadPoolExecutor

import pytest

from accounts import AccountStore, InsufficientCredits


def store(tmp_path, ttl=3600):
    return AccountStore(tmp_path / "accounts.sqlite3", session_ttl=ttl)


def seed_credits(db_path, user_id, credits):
    with sqlite3.connect(db_path) as db:
        db.execute("UPDATE users SET credits=? WHERE id=?", (credits, user_id))


def test_account_database_file_is_owner_only_on_posix(tmp_path):
    import os

    if os.name != "posix":
        pytest.skip("POSIX file permissions are not available on this platform")
    accounts = store(tmp_path)
    mode = stat.S_IMODE((tmp_path / "accounts.sqlite3").stat().st_mode)
    assert mode == 0o600


def test_passwords_are_hashed_and_authentication_is_case_insensitive(tmp_path):
    accounts = store(tmp_path)
    user_id = accounts.register("Creator@Example.com", "correct-horse-battery")
    assert accounts.authenticate("creator@example.com", "correct-horse-battery") == user_id
    assert accounts.authenticate("creator@example.com", "incorrect-password") is None
    with sqlite3.connect(accounts.path) as db:
        salt, digest = db.execute(
            "SELECT password_salt,password_hash FROM users WHERE id=?", (user_id,)
        ).fetchone()
    assert b"correct-horse-battery" not in digest
    assert len(salt) == 16 and len(digest) == 32


def test_authentication_rejects_password_over_registration_limit(tmp_path):
    accounts = store(tmp_path)
    accounts.register("bounded@example.com", "a-strong-password")
    assert accounts.authenticate("bounded@example.com", "x" * 257) is None


def test_registration_rejects_weak_password_and_duplicate_email(tmp_path):
    accounts = store(tmp_path)
    with pytest.raises(ValueError):
        accounts.register("person@example.com", "short")
    accounts.register("person@example.com", "a-strong-password")
    with pytest.raises(ValueError, match="already exists"):
        accounts.register("PERSON@example.com", "another-strong-password")


def test_session_token_is_not_stored_and_expires_or_can_be_revoked(tmp_path):
    accounts = store(tmp_path, ttl=120)
    user_id = accounts.register("session@example.com", "a-strong-password")
    token = accounts.create_session(user_id, now=1000)
    assert accounts.resolve_session(token, now=1001) == user_id
    with sqlite3.connect(accounts.path) as db:
        stored_hash = db.execute("SELECT token_hash FROM sessions").fetchone()[0]
    import hashlib
    assert stored_hash == hashlib.sha256(token.encode("ascii")).hexdigest()
    assert token not in stored_hash
    assert accounts.resolve_session(token, now=1120) is None
    token2 = accounts.create_session(user_id, now=2000)
    accounts.revoke_session(token2)
    assert accounts.resolve_session(token2, now=2001) is None


def test_job_ownership_is_persistent_and_isolated_between_accounts(tmp_path):
    accounts = store(tmp_path)
    alice = accounts.register("alice@example.com", "alice-strong-password")
    bob = accounts.register("bob@example.com", "bob--strong-password")
    job_id = "a" * 32
    accounts.create_job(job_id, alice)
    reopened = AccountStore(accounts.path)
    assert reopened.owns_job(job_id, alice)
    assert not reopened.owns_job(job_id, bob)
    assert not reopened.owns_job("b" * 32, alice)


def test_credit_debit_is_idempotent_and_persistent(tmp_path):
    accounts = store(tmp_path)
    user_id = accounts.register("credits@example.com", "credits-strong-password")
    seed_credits(accounts.path, user_id, 10)
    assert accounts.debit_credits(user_id, 4, "job-123") == 6
    # A retry with the same key and amount must not debit twice.
    assert accounts.debit_credits(user_id, 4, "job-123") == 6
    # Reusing the same key for a different charge must fail closed.
    with pytest.raises(ValueError, match="different amount"):
        accounts.debit_credits(user_id, 5, "job-123")
    assert AccountStore(accounts.path).balance(user_id) == 6


def test_credit_debit_rejects_insufficient_balance_without_partial_update(tmp_path):
    accounts = store(tmp_path)
    user_id = accounts.register("poor@example.com", "poor-strong-password")
    seed_credits(accounts.path, user_id, 2)
    with pytest.raises(InsufficientCredits):
        accounts.debit_credits(user_id, 3, "job-too-expensive")
    assert accounts.balance(user_id) == 2


def test_concurrent_credit_debits_cannot_overspend(tmp_path):
    accounts = store(tmp_path)
    user_id = accounts.register("race@example.com", "race-strong-password")
    seed_credits(accounts.path, user_id, 5)

    def debit(index):
        try:
            accounts.debit_credits(user_id, 1, f"request-{index}")
            return True
        except InsufficientCredits:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(debit, range(10)))
    assert sum(results) == 5
    assert accounts.balance(user_id) == 0


def test_oversized_login_is_rejected_before_pbkdf2(tmp_path, monkeypatch):
    accounts = store(tmp_path)
    accounts.register("guard@example.com", "a-strong-password")

    def unexpected_hash(*_args, **_kwargs):
        pytest.fail("PBKDF2 must not run for an oversized login password")

    monkeypatch.setattr(accounts, "_password_hash", unexpected_hash)
    assert accounts.authenticate("guard@example.com", "x" * 257) is None


def test_oversized_session_revocation_is_rejected_before_hashing(tmp_path, monkeypatch):
    accounts = store(tmp_path)
    user_id = accounts.register("revoke@example.com", "a-strong-password")
    token = accounts.create_session(user_id)

    def unexpected_hash(*_args, **_kwargs):
        pytest.fail("Session revocation must not hash oversized attacker-controlled input")

    with monkeypatch.context() as patch:
        patch.setattr("accounts.hashlib.sha256", unexpected_hash)
        accounts.revoke_session("x" * 257)

    assert accounts.resolve_session(token) == user_id


def test_oversized_email_is_rejected_before_database_lookup_or_pbkdf2(tmp_path, monkeypatch):
    accounts = store(tmp_path)
    oversized_email = "a" * 250 + "@example.com"

    with pytest.raises(ValueError, match="Invalid email"):
        accounts.register(oversized_email, "a-strong-password")

    def unexpected_hash(*_args, **_kwargs):
        pytest.fail("PBKDF2 must not run for an oversized login email")

    monkeypatch.setattr(accounts, "_password_hash", unexpected_hash)
    assert accounts.authenticate(oversized_email, "a-strong-password") is None



def test_non_ascii_session_tokens_are_rejected_before_hashing(tmp_path, monkeypatch):
    accounts = store(tmp_path)
    user_id = accounts.register("unicode-session@example.com", "a-strong-password")
    valid_token = accounts.create_session(user_id)

    def unexpected_hash(*_args, **_kwargs):
        pytest.fail("Malformed non-ASCII session tokens must be rejected before hashing")

    with monkeypatch.context() as patch:
        patch.setattr("accounts.hashlib.sha256", unexpected_hash)
        assert accounts.resolve_session("token-\u2603") is None
        accounts.revoke_session("token-\u2603")
        assert accounts.resolve_session("\ud800") is None
        accounts.revoke_session("\ud800")

    assert accounts.resolve_session(valid_token) == user_id

def test_account_store_closes_each_sqlite_connection(tmp_path, monkeypatch):
    accounts = store(tmp_path)
    original_connect = sqlite3.connect
    opened = []

    def tracking_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr("accounts.sqlite3.connect", tracking_connect)

    with accounts._connect() as db:
        assert db.execute("SELECT 1").fetchone()[0] == 1

    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        opened[0].execute("SELECT 1")

def test_account_store_rolls_back_and_closes_connection_after_error(tmp_path, monkeypatch):
    accounts = store(tmp_path)
    user_id = accounts.register("rollback@example.com", "rollback-strong-password")
    seed_credits(accounts.path, user_id, 10)

    original_connect = sqlite3.connect
    opened = []

    def tracking_connect(*args, **kwargs):
        connection = original_connect(*args, **kwargs)
        opened.append(connection)
        return connection

    monkeypatch.setattr("accounts.sqlite3.connect", tracking_connect)

    with pytest.raises(RuntimeError, match="force rollback"):
        with accounts._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE users SET credits=0 WHERE id=?", (user_id,))
            raise RuntimeError("force rollback")

    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        opened[0].execute("SELECT 1")
    assert accounts.balance(user_id) == 10


def test_job_owner_cannot_be_reassigned_or_created_for_unknown_account(tmp_path):
    accounts = store(tmp_path)
    alice = accounts.register("alice-owner@example.com", "alice-owner-strong-password")
    bob = accounts.register("bob-owner@example.com", "bob-owner-strong-password")
    job_id = "c" * 32

    accounts.create_job(job_id, alice)

    # A retry or conflicting request must never transfer an existing job to Bob.
    with pytest.raises(sqlite3.IntegrityError):
        accounts.create_job(job_id, bob)
    assert accounts.owns_job(job_id, alice)
    assert not accounts.owns_job(job_id, bob)

    # Foreign-key enforcement also prevents orphan jobs with no account owner.
    with pytest.raises(sqlite3.IntegrityError):
        accounts.create_job("d" * 32, "missing-account")
