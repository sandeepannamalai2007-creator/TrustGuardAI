import json
import logging
import os
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta

import timing_window
from config import settings

logger = logging.getLogger(__name__)

# Default Session TTL (1 hour)
TTL_SECONDS = 3600

# Try connecting to Redis
REDIS_CONNECTED = False
redis_client = None
_RedisError: type[Exception] = Exception

try:
    import redis
    _RedisError = redis.RedisError
    # Use the configured host/credentials (previously hard-coded to localhost without auth,
    # so in Docker the session store silently fell back to SQLite).
    redis_client = redis.Redis.from_url(
        settings.get_redis_url(),
        decode_responses=True,
        socket_timeout=settings.REDIS_TIMEOUT,
        socket_connect_timeout=settings.REDIS_TIMEOUT,
    )
    redis_client.ping()
    REDIS_CONNECTED = True
    logger.info(f"[SUCCESS] Session Manager: Connected to Redis at {settings.REDIS_HOST}:{settings.REDIS_PORT}")
except (_RedisError, ImportError, AttributeError, ConnectionError) as e:
    redis_client = None
    REDIS_CONNECTED = False
    logger.warning(f"[WARNING] Session Manager: Redis unavailable ({e}). Falling back to local SQLite session store.")

# SQLite Fallback Setup
DB_PATH = os.environ.get("TRUSTGUARD_SESSION_DB_PATH") or os.path.join(os.path.dirname(__file__), "sessions.db")
_sqlite_ready = False


def init_sqlite_store():
    global _sqlite_ready
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                session_data TEXT,
                expires_at TIMESTAMP
            )
        """)
        conn.commit()
        _sqlite_ready = True
    finally:
        conn.close()


def _ensure_sqlite_store():
    if not _sqlite_ready:
        init_sqlite_store()


def _handle_redis_error(exc: Exception):
    """Fail closed in production; initialize SQLite lazily for non-production fallback."""
    if settings.ENV.lower() == "production":
        raise exc
    logger.warning(f"Redis fallback triggered: {exc}")
    _ensure_sqlite_store()


if not REDIS_CONNECTED:
    init_sqlite_store()


def create_session(
    user_id: str,
    demo_mode: bool,
    ttl_seconds: int | None = None,
    security_state: str = "NORMAL",
    low_trust_count: int = 0,
    step_up_flagged: bool = False,
):
    session_id = str(uuid.uuid4())
    session = {
        "session_id": session_id,
        "user_id": user_id,
        "status": "enrolling",
        "created_at": datetime.now(UTC).isoformat(),
        "demo_mode": demo_mode,
        "trust_score": 100,
        "security_state": security_state,
        "low_trust_count": int(low_trust_count),
        "high_trust_count": 0,
        "step_up_flagged": bool(step_up_flagged),
        "ttl_seconds": int(ttl_seconds or TTL_SECONDS),
    }
    # One-time nonce the first monitoring window must carry (see timing_window).
    now = timing_window.clock()
    session["started_at"] = now
    timing_window.issue_nonce(session, now)
    save_session(session_id, session)
    return session


def get_session(session_id: str):
    if REDIS_CONNECTED and redis_client is not None:
        try:
            data = redis_client.get(session_id)
            if data:
                return json.loads(data)
            return None
        except (_RedisError, AttributeError) as e:
            _handle_redis_error(e)

    _ensure_sqlite_store()
    # SQLite Lookup
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT session_data, expires_at FROM sessions WHERE session_id = ?", (session_id,))
        row = cursor.fetchone()
    finally:
        conn.close()

    if row:
        data_str, expires_str = row
        expires_at = datetime.fromisoformat(expires_str)
        # Handle both naive and timezone-aware datetimes safely
        now_dt = datetime.now(UTC)

        if now_dt < expires_at:
            return json.loads(data_str)
        else:
            # Clean up expired session
            delete_session(session_id)
    return None


def save_session(session_id: str, session: dict):
    ttl = int(session.get("ttl_seconds") or TTL_SECONDS)
    if REDIS_CONNECTED and redis_client is not None:
        try:
            redis_client.setex(session_id, ttl, json.dumps(session))
            return
        except (_RedisError, AttributeError) as e:
            _handle_redis_error(e)

    _ensure_sqlite_store()
    # SQLite Save
    expires_at = datetime.now(UTC) + timedelta(seconds=ttl)
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute("""
            INSERT OR REPLACE INTO sessions (session_id, session_data, expires_at)
            VALUES (?, ?, ?)
        """, (session_id, json.dumps(session), expires_at.isoformat()))
        conn.commit()
    finally:
        conn.close()


def delete_session(session_id: str):
    if REDIS_CONNECTED and redis_client is not None:
        try:
            redis_client.delete(session_id)
            return
        except (_RedisError, AttributeError) as e:
            _handle_redis_error(e)

    _ensure_sqlite_store()
    # SQLite Delete
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
        conn.commit()
    finally:
        conn.close()


def prune_expired_sessions():
    """
    Data Retention & Cleanup: Purges expired session state records from storage.
    """
    if REDIS_CONNECTED:
        return  # Redis handles TTL automatically

    _ensure_sqlite_store()
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM sessions WHERE expires_at < ?", (datetime.now(UTC).isoformat(),))
        deleted_count = cursor.rowcount
        conn.commit()
    finally:
        conn.close()
    if deleted_count > 0:
        logger.info(f"[RETENTION] Pruned {deleted_count} expired session store records.")


def set_exam_session_id(session_id: str, exam_session_id: int):
    session = get_session(session_id)
    if session is not None:
        session["exam_session_id"] = exam_session_id
        save_session(session_id, session)

