"""Client IP resolution behind proxies (rate limits, admin-PIN lockout, audit log)."""
import pytest
import rate_limit
from config import settings
from starlette.requests import Request


def _req(peer: str, headers: dict[str, str]) -> Request:
    return Request({
        "type": "http", "method": "GET", "path": "/", "query_string": b"",
        "client": (peer, 1234),
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
    })


@pytest.fixture
def render_like(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", ["10.0.0.0/8", "127.0.0.1"])
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "")


def test_direct_client_cannot_spoof_forwarded_headers(render_like):
    req = _req("203.0.113.9", {"X-Forwarded-For": "1.2.3.4", "True-Client-IP": "1.2.3.4"})
    assert rate_limit.resolve_client_ip(req) == "203.0.113.9"


def test_forwarded_for_is_read_right_to_left(render_like):
    # Render appends the real client to whatever the client sent; the leftmost entry is forged.
    req = _req("10.1.2.3", {"X-Forwarded-For": "6.6.6.6, 198.51.100.7, 10.9.9.9"})
    assert rate_limit.resolve_client_ip(req) == "198.51.100.7"


def test_configured_edge_header_wins_and_is_validated(render_like, monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", "True-Client-IP")
    req = _req("10.1.2.3", {"True-Client-IP": "198.51.100.8", "X-Forwarded-For": "6.6.6.6, 198.51.100.7"})
    assert rate_limit.resolve_client_ip(req) == "198.51.100.8"
    junk = _req("10.1.2.3", {"True-Client-IP": "not-an-ip", "X-Forwarded-For": "198.51.100.7"})
    assert rate_limit.resolve_client_ip(junk) == "198.51.100.7"


def test_two_visitors_behind_one_proxy_get_separate_keys(render_like):
    a = rate_limit.get_identifier_and_ip(_req("10.1.2.3", {"X-Forwarded-For": "198.51.100.1"}))
    b = rate_limit.get_identifier_and_ip(_req("10.1.2.3", {"X-Forwarded-For": "198.51.100.2"}))
    assert a != b


def test_deps_client_ip_uses_the_same_resolver(render_like):
    import deps
    assert deps.client_ip(_req("10.1.2.3", {"X-Forwarded-For": "198.51.100.3"})) == "198.51.100.3"
