"""Read-only proctor dashboard API (/admin/*)."""
import pytest
from config import settings
from db_models import ExamSession
from testing_utils import Typist, start_session

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


@pytest.fixture
def admin(client):
    token = client.post("/admin/login", json={"admin_pin": settings.ADMIN_PIN}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _typist(client, user_id, seed=1):
    from testing_utils import register

    register(client, user_id)
    r = client.post("/session/start", json={"user_id": user_id, "password": "correct-horse-battery"},
                    headers={"User-Agent": UA})
    return Typist(client, r.json(), seed=seed)


def _enrolled(client, user_id, seed=1):
    import profile_service
    t = _typist(client, user_id, seed)
    for _ in range(profile_service.ENROLLMENT_WINDOWS + 1):
        assert t.send().status_code == 200
    return t


def test_every_dashboard_endpoint_needs_an_admin_token(client):
    student = start_session(client, json={"user_id": "nosy"}).json()
    as_student = {"Authorization": f"Bearer {student['access_token']}"}
    for path in ("/admin/overview", "/admin/sessions", "/admin/threats", "/admin/audit", "/admin/students",
                 f"/admin/sessions/{student['session_id']}"):
        assert client.get(path).status_code == 401, path
        assert client.get(path, headers=as_student).status_code == 403, path


def test_sessions_list_shows_live_state_and_device(client, admin):
    good = _enrolled(client, "steady", seed=1)
    bot = _enrolled(client, "scripted", seed=2)
    bot.send(dwell=100, flight=100, n=20, jitter=False)

    rows = {r["user_id"]: r for r in client.get("/admin/sessions", headers=admin).json()}
    assert rows["steady"]["security_state"] == "NORMAL"
    assert rows["steady"]["active"] is True
    assert rows["steady"]["device"] == "Chrome, Windows"
    assert rows["steady"]["trust_score"] is not None
    assert rows["steady"]["session_id"] == good.sid
    assert rows["scripted"]["security_state"] == "LOCKED"

    locked = client.get("/admin/sessions", params={"state": "LOCKED"}, headers=admin).json()
    assert [r["user_id"] for r in locked] == ["scripted"]
    assert client.get("/admin/sessions", params={"q": "stea"}, headers=admin).json()[0]["user_id"] == "steady"
    assert client.get("/admin/sessions", params={"state": "BOGUS"}, headers=admin).status_code == 422


def test_session_detail_has_history_events_and_account_lock(client, admin):
    t = _enrolled(client, "detailed")
    t.send(dwell=100, flight=100, n=20, jitter=False)
    d = client.get(f"/admin/sessions/{t.sid}", headers=admin).json()
    assert d["security_state"] == "LOCKED"
    assert d["account_locked"] is True
    assert "Scripted" in d["account_lock_reason"]
    assert len(d["trust_history"]) >= 1
    assert any(e["action"] == "session_lock" for e in d["events"])
    assert client.get("/admin/sessions/not-a-session", headers=admin).status_code == 404


def test_threats_lists_non_normal_sessions_most_severe_first(client, admin):
    _enrolled(client, "calm", seed=3)
    bot = _enrolled(client, "botty", seed=4)
    bot.send(dwell=100, flight=100, n=20, jitter=False)
    threats = client.get("/admin/threats", headers=admin).json()
    assert [t["session"]["user_id"] for t in threats] == ["botty"]
    assert threats[0]["severity"] == "critical"
    assert threats[0]["reasons"]


def test_overview_counts_and_trend(client, admin):
    _enrolled(client, "ov1", seed=5)
    bot = _enrolled(client, "ov2", seed=6)
    bot.send(dwell=100, flight=100, n=20, jitter=False)
    o = client.get("/admin/overview", headers=admin).json()
    assert o["active_sessions"] == 2
    assert o["states"]["LOCKED"] == 1 and o["states"]["NORMAL"] == 1
    assert o["needs_review"] == 1
    assert o["locked_accounts"] == 1
    assert o["accept_threshold"] == 50
    assert len(o["trust_trend"]) == 12
    assert sum(b["windows"] for b in o["trust_trend"]) >= 1
    assert o["recent_events"]
    assert client.get("/admin/overview", params={"window_minutes": 5}, headers=admin).status_code == 422


def test_signing_out_ends_the_session(client, admin, db_session):
    t = _enrolled(client, "leaver")
    r = client.post("/session/end", json={"session_id": t.sid}, headers=t.headers)
    assert r.status_code == 200
    assert client.get("/admin/sessions", headers=admin).json() == []
    row = db_session.query(ExamSession).filter_by(session_uuid=t.sid).one()
    assert row.end_time is not None


def test_stale_sessions_are_not_active(client, admin, db_session):
    from datetime import timedelta

    t = _enrolled(client, "gone")
    row = db_session.query(ExamSession).filter_by(session_uuid=t.sid).one()
    row.last_seen_at = row.last_seen_at - timedelta(minutes=10)
    db_session.commit()
    assert client.get("/admin/sessions", headers=admin).json() == []
    assert client.get("/admin/sessions", params={"active_only": False}, headers=admin).json()[0]["active"] is False


def test_audit_log_filters_and_pages(client, admin):
    for i in range(3):
        start_session(client, json={"user_id": f"auditee{i}"})
    page = client.get("/admin/audit", params={"limit": 2}, headers=admin).json()
    assert len(page["items"]) == 2 and page["next_before_id"]
    older = client.get("/admin/audit", params={"limit": 2, "before_id": page["next_before_id"]}, headers=admin).json()
    assert all(e["id"] < page["next_before_id"] for e in older["items"])
    regs = client.get("/admin/audit", params={"action": "register"}, headers=admin).json()["items"]
    assert regs and all(e["action"] == "register" for e in regs)
    assert client.get("/admin/audit", params={"q": "auditee1"}, headers=admin).json()["items"]


def test_students_show_enrollment_and_locks(client, admin):
    _enrolled(client, "fullyenrolled")
    _typist(client, "halfway").send()
    rows = {s["user_id"]: s for s in client.get("/admin/students", headers=admin).json()}
    assert rows["fullyenrolled"]["enrollment_status"] == "COMPLETE"
    assert rows["halfway"]["enrollment_status"] == "ENROLLING"
    assert rows["halfway"]["baseline_windows"] == 1
    assert rows["halfway"]["account_locked"] is False


def test_behavior_compares_windows_with_the_baseline(client, admin):
    import profile_service
    t = _enrolled(client, "behaver")
    for _ in range(3):
        t.send(dwell=180, flight=300)
    b = client.get(f"/admin/sessions/{t.sid}/behavior", headers=admin).json()
    assert b["enrollment_status"] == "COMPLETE" and b["baseline_windows"] >= profile_service.ENROLLMENT_WINDOWS
    assert set(b["baseline"]) == {"avg_dwell_time_ms", "avg_flight_time_ms", "typing_speed_cps"}
    assert 80 < b["baseline"]["avg_dwell_time_ms"]["mean"] < 130
    assert b["baseline"]["avg_dwell_time_ms"]["spread"] > 0
    assert len(b["windows"]) >= 4
    assert b["windows"][-1]["avg_dwell_time_ms"] > b["baseline"]["avg_dwell_time_ms"]["mean"]
    assert client.get("/admin/sessions/nope/behavior", headers=admin).status_code == 404


def test_behavior_before_enrollment_has_no_baseline(client, admin):
    t = _typist(client, "newcomer")
    t.send()
    b = client.get(f"/admin/sessions/{t.sid}/behavior", headers=admin).json()
    assert b["enrollment_status"] == "ENROLLING" and b["baseline"] == {} and b["windows"] == []


def test_audit_export_needs_pin_and_neutralises_formulas(client, admin):
    import csv
    import io

    start_session(client, json={"user_id": "=HYPERLINK(\"evil\")"})
    assert client.get("/admin/audit/export", headers=admin).status_code == 403
    r = client.get("/admin/audit/export", headers={**admin, "X-Admin-PIN": settings.ADMIN_PIN})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:4] == ["id", "timestamp_utc", "actor", "action"]
    actors = [row[2] for row in rows[1:]]
    assert "'=HYPERLINK(\"evil\")" in actors and "=HYPERLINK(\"evil\")" not in actors
    assert all(len(row[-1]) == 64 for row in rows[1:])
    only = client.get("/admin/audit/export", params={"action": "register"},
                      headers={**admin, "X-Admin-PIN": settings.ADMIN_PIN}).text
    assert all(row[3] == "register" for row in list(csv.reader(io.StringIO(only)))[1:])


def test_audit_verify_reports_the_latest_hash(client, admin):
    start_session(client, json={"user_id": "chained"})
    v = client.get("/admin/audit/verify", headers=admin).json()
    assert v["valid"] is True and len(v["latest_hash"]) == 64
    assert client.get("/admin/audit", headers=admin).json()["items"][0]["event_hash"] == v["latest_hash"]
