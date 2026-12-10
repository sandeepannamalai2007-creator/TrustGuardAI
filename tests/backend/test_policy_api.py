"""Admin-editable security policy: validation, audit, and every setting taking effect."""
import time
from datetime import timedelta

import pytest
from auth import decode_access_token
from config import settings
from db_models import AuditLog, Student, TrustLog, _utcnow
from retention import enforce_data_retention_policy
from testing_utils import TEST_PASSWORD, Typist, register, start_session


@pytest.fixture
def admin(client):
    token = client.post("/admin/login", json={"admin_pin": settings.ADMIN_PIN}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _set(client, admin, **changes):
    return client.put("/admin/policy", json={"admin_pin": settings.ADMIN_PIN, **changes}, headers=admin)


def test_defaults_match_the_shipped_behaviour(client, admin):
    p = client.get("/admin/policy", headers=admin).json()
    assert p["accept_threshold"] == 50 and p["adaptive_threshold"] is False
    assert (p["escalation_windows"], p["deescalation_windows"], p["max_step_up_failures"]) == (3, 2, 2)
    assert (p["max_failed_logins"], p["login_lockout_minutes"], p["session_timeout_minutes"]) == (5, 15, 60)
    assert p["updated_by"] is None
    assert p["limits"]["accept_threshold"] == [20, 90]


def test_policy_needs_admin_token_and_pin(client, admin):
    student = start_session(client, json={"user_id": "notadmin"}).json()
    as_student = {"Authorization": f"Bearer {student['access_token']}"}
    assert client.get("/admin/policy", headers=as_student).status_code == 403
    assert client.put("/admin/policy", json={"admin_pin": settings.ADMIN_PIN, "accept_threshold": 30},
                      headers=as_student).status_code == 403
    assert client.put("/admin/policy", json={"admin_pin": "0000", "accept_threshold": 30},
                      headers=admin).status_code == 403


def test_bad_values_are_rejected(client, admin):
    assert _set(client, admin, accept_threshold=95).status_code == 422
    assert _set(client, admin, escalation_windows=0).status_code == 422
    assert _set(client, admin, make_everyone_admin=True).status_code == 422
    assert client.get("/admin/policy", headers=admin).json()["accept_threshold"] == 50


def test_changes_are_saved_and_audit_logged(client, admin, db_session):
    r = _set(client, admin, accept_threshold=60, max_failed_logins=4)
    assert r.status_code == 200
    assert r.json()["accept_threshold"] == 60 and r.json()["updated_by"] == "admin"
    log = db_session.query(AuditLog).filter_by(action="policy_update").one()
    assert "accept_threshold 50.0 -> 60.0" in log.details and "max_failed_logins 5 -> 4" in log.details

    assert _set(client, admin, accept_threshold=60).status_code == 200  # no change, no new entry
    assert db_session.query(AuditLog).filter_by(action="policy_update").count() == 1


def test_sign_in_lockout_follows_policy(client, admin):
    _set(client, admin, max_failed_logins=3, login_lockout_minutes=5)
    register(client, "fumbler")
    for _ in range(3):
        client.post("/session/start", json={"user_id": "fumbler", "password": "wrong-password"})
    r = client.post("/session/start", json={"user_id": "fumbler", "password": TEST_PASSWORD})
    assert r.status_code == 429
    assert "5 minutes" in r.json()["detail"]


def test_step_up_attempts_follow_policy(client, admin, db_session):
    import profile_service
    _set(client, admin, max_step_up_failures=3)
    t = Typist(client, start_session(client, json={"user_id": "threetries"}).json())
    for _ in range(profile_service.ENROLLMENT_WINDOWS):
        t.send()
    statuses = [client.post("/session/step-up/verify", json={"session_id": t.sid, "pin": "000000"},
                            headers=t.headers).status_code for _ in range(3)]
    assert statuses == [401, 401, 423]
    assert db_session.query(Student).filter_by(student_id="threetries").one().review_locked_at is not None


def test_threshold_and_escalation_follow_policy(client, admin):
    _set(client, admin, accept_threshold=90, adaptive_threshold=False, escalation_windows=1)
    t = Typist(client, start_session(client, json={"user_id": "strict"}).json(), seed=7)
    r = t.send().json()
    while r["status"] == "enrolling":
        r = t.send().json()
    # First scored window: the policy threshold applies with no per-student shift...
    assert r["adaptive_threshold"] == 90.0
    # ...and a single low window is enough to escalate.
    assert r["trust_score"] < 90
    assert r["security_state"] == "SUSPICIOUS"


def test_session_timeout_sets_token_lifetime(client, admin):
    _set(client, admin, session_timeout_minutes=10)
    token = start_session(client, json={"user_id": "shortlived"}).json()["access_token"]
    lifetime = decode_access_token(token)["exp"] - time.time()
    assert 590 <= lifetime <= 610


def test_retention_follows_policy(client, admin, db_session):
    _set(client, admin, trust_log_retention_days=7)
    db_session.add(TrustLog(session_id=None, timestamp=_utcnow() - timedelta(days=8), trust_score=80.0))
    db_session.add(TrustLog(session_id=None, timestamp=_utcnow() - timedelta(days=6), trust_score=80.0))
    db_session.commit()
    result = enforce_data_retention_policy(db_session)
    assert result["deleted_trust_logs"] == 1
    assert result["trust_logs_retention_days"] == 7
