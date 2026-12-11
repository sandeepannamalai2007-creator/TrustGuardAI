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


def _valid_ip(value: str) -> str | None:
    try:
        return str(ipaddress.ip_address(value.strip()))
    except ValueError:
        return None


def resolve_client_ip(request: Request) -> str:
    """The real client IP, for audit logs, rate limits and lockouts.

    Forwarded headers are only read when the socket peer is a trusted proxy
    (settings.TRUSTED_PROXIES), so a client connecting directly can't spoof them.
    Behind a trusted proxy:
    - settings.CLIENT_IP_HEADER (e.g. True-Client-IP, set by Cloudflare in front of
      Render) wins: the edge overwrites it, so clients can't forge it;
    - otherwise X-Forwarded-For is read right to left and the first hop that isn't
      itself a trusted proxy is the client. Never the leftmost entry: proxies such as
      Render's append to a client-supplied header rather than replacing it.
    """
    socket_ip = request.client.host if request.client else "127.0.0.1"
    if not _is_trusted_proxy(socket_ip):
        return socket_ip
    if settings.CLIENT_IP_HEADER:
        ip = _valid_ip(request.headers.get(settings.CLIENT_IP_HEADER, ""))
        if ip:
            return ip
    hops = [h for h in request.headers.get("X-Forwarded-For", "").split(",") if h.strip()]
    for hop in reversed(hops):
        ip = _valid_ip(hop)
        if ip and not _is_trusted_proxy(ip):
            return ip
    return _valid_ip(request.headers.get("X-Real-IP", "")) or socket_ip


def get_identifier_and_ip(request: Request) -> str:
    """Rate-limit key: client IP plus the user/session from the bearer token."""
    client_ip = resolve_client_ip(request)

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
