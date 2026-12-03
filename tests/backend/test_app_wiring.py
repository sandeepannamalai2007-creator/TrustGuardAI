"""App-level wiring: dashboard hosting and security headers."""


def test_root_redirects_to_dashboard(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code in (302, 307)
    assert r.headers["location"] == "/app/"


def test_dashboard_is_served_with_ui_policy(client):
    r = client.get("/app/")
    assert r.status_code == 200 and "<html" in r.text.lower()
    csp = r.headers["content-security-policy"]
    assert "fonts.googleapis.com" in csp and "frame-ancestors 'none'" in csp


def test_api_responses_keep_the_strict_policy(client):
    r = client.get("/live")
    assert r.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none';"
    assert r.headers["x-frame-options"] == "DENY"


def test_metrics_accept_an_admin_token_in_production(client, monkeypatch):
    from auth import create_access_token
    from config import settings

    monkeypatch.setattr(settings, "ENV", "production")
    admin = create_access_token({"sub": "admin", "session_id": "admin_session", "role": "admin"})
    user = create_access_token({"sub": "u", "session_id": "s", "role": "user"})
    assert client.get("/metrics", headers={"Authorization": f"Bearer {admin}"}).status_code == 200
    assert client.get("/metrics", headers={"Authorization": f"Bearer {user}"}).status_code == 403
    assert client.get("/metrics").status_code == 403
