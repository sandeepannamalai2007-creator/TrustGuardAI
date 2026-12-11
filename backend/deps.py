"""Small helpers shared by the API routers."""
import hmac

from config import settings
from fastapi import HTTPException, Request
from rate_limit import resolve_client_ip
from session_manager import get_session


def client_ip(request: Request) -> str:
    """Real client IP (forwarded headers honoured only from trusted proxies)."""
    return resolve_client_ip(request)


def get_owned_session(session_id: str, token_payload: dict) -> dict:
    """Return the session if the bearer token owns it.

    The token's session_id must match the requested one, and the token's user
    must be the session's user; otherwise 403 (or 404 for an unknown session).
    """
    if session_id != token_payload.get("session_id"):
        raise HTTPException(status_code=403, detail="Session ID in JWT token does not match requested session ID")
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")
    if session.get("user_id") != token_payload.get("sub"):
        raise HTTPException(status_code=403, detail="User ID in JWT token does not match session user ID")
    return session


def admin_pin_ok(pin: str | None) -> bool:
    """Constant-time comparison with the configured admin PIN."""
    return bool(pin) and hmac.compare_digest(str(pin), settings.ADMIN_PIN)
