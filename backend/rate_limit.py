"""Rate limiting keyed on client IP + authenticated identity."""
import ipaddress
import logging

from auth import decode_access_token
from config import settings
from fastapi import Request
from slowapi import Limiter

logger = logging.getLogger(__name__)


def _is_trusted_proxy(socket_ip: str) -> bool:
    """Return True if socket_ip matches any literal entry or CIDR range in TRUSTED_PROXIES."""
    if "*" in settings.TRUSTED_PROXIES or socket_ip in settings.TRUSTED_PROXIES:
        return True
    try:
        addr = ipaddress.ip_address(socket_ip)
    except ValueError:
        return False
    for entry in settings.TRUSTED_PROXIES:
        try:
            if addr in ipaddress.ip_network(entry, strict=False):
                return True
        except ValueError:
            continue
    return False


def get_identifier_and_ip(request: Request) -> str:
    """Rate-limit key: client IP plus the user/session from the bearer token.

    Forwarded headers (X-Forwarded-For / X-Real-IP) are only trusted when the
    socket peer matches settings.TRUSTED_PROXIES, so clients can't spoof IPs.
    """
    socket_ip = request.client.host if request.client else "127.0.0.1"
    if _is_trusted_proxy(socket_ip):
        client_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.headers.get("X-Real-IP", "").strip()
            or socket_ip
        )
    else:
        client_ip = socket_ip

    session_id = request.headers.get("X-Session-ID") or request.query_params.get("session_id", "")
    user_id = ""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        try:
            payload = decode_access_token(auth_header.split(" ")[1])
            user_id = payload.get("sub", "")
            session_id = session_id or payload.get("session_id", "")
        except Exception as e:  # noqa: BLE001 - an invalid token just means "anonymous"
            logger.debug(f"Rate limiter could not decode token: {e}")

    return f"{client_ip}:{user_id or session_id or 'anonymous'}"


# Redis-backed in production so limits hold across workers; in-memory otherwise.
_storage_uri = settings.get_redis_url() if (settings.REDIS_HOST and settings.ENV.lower() == "production") else "memory://"
limiter = Limiter(key_func=get_identifier_and_ip, storage_uri=_storage_uri)
