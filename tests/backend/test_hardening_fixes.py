"""Regression tests for Priority 1 and Priority 2 security, session, and CORS fixes."""
import concurrent.futures
import csv
import io
from unittest.mock import MagicMock

import pytest
import redis
import session_manager
from audit_service import record_audit_event, verify_audit_log_chain
from auth import decode_access_token
from config import settings
from database import Base
from db_models import AuditLog, ExamSession, Student, TrustLog
from main import app
from metrics import metrics_collector
from rate_limit import get_identifier_and_ip
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from testing_utils import TEST_PASSWORD, TEST_PIN, Typist, register, start_session


def _admin_headers(client):
    res = client.post("/admin/login", json={"admin_pin": settings.ADMIN_PIN})
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_cors_allows_put_preflight(client):
    origin = settings.ALLOWED_ORIGINS[0]
    res = client.options(
        "/admin/policy",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "PUT",
            "Access-Control-Request-Headers": "Authorization,Content-Type",
        },
    )
    assert res.status_code == 200
    assert "PUT" in res.headers.get("access-control-allow-methods", "")


def test_trusted_proxies_cidr_matching(monkeypatch):
    monkeypatch.setattr(settings, "TRUSTED_PROXIES", ["172.16.0.0/12"])

    trusted_req = MagicMock()
    trusted_req.client.host = "172.18.0.5"
    trusted_req.headers = {"X-Forwarded-For": "198.51.100.7"}
    trusted_req.query_params = {}
    assert get_identifier_and_ip(trusted_req).startswith("198.51.100.7:")

    untrusted_req = MagicMock()
    untrusted_req.client.host = "192.168.1.5"
    untrusted_req.headers = {"X-Forwarded-For": "198.51.100.7"}
    untrusted_req.query_params = {}
    assert get_identifier_and_ip(untrusted_req).startswith("192.168.1.5:")


def test_session_manager_fail_closed_in_prod_and_lazy_sqlite_in_dev(client, tmp_path, monkeypatch):
    broken_redis = MagicMock()
    broken_redis.get.side_effect = redis.RedisError("connection lost")
    broken_redis.setex.side_effect = redis.RedisError("connection lost")

    monkeypatch.setattr(session_manager, "REDIS_CONNECTED", True)
    monkeypatch.setattr(session_manager, "redis_client", broken_redis)
    monkeypatch.setattr(session_manager, "DB_PATH", str(tmp_path / "sessions.db"))
    monkeypatch.setattr(session_manager, "_sqlite_ready", False)
    monkeypatch.setattr(settings, "ENV", "production")

    with pytest.raises(redis.RedisError):
        session_manager.get_session("some-session")

    token = _admin_headers(client)
    res = client.post(
        "/session/override/lock",
        json={"session_id": "some-session", "admin_pin": settings.ADMIN_PIN},
        headers=token,
    )
    assert res.status_code == 503

    # In development, Redis errors initialize SQLite lazily instead of crashing.
    monkeypatch.setattr(settings, "ENV", "development")
    session_manager.save_session("dev-fallback-id", {"user_id": "dev", "ttl_seconds": 120})
    loaded = session_manager.get_session("dev-fallback-id")
    assert loaded == {"user_id": "dev", "ttl_seconds": 120}


def test_overview_reports_live_redis_connected_flag(client, monkeypatch):
    headers = _admin_headers(client)
    monkeypatch.setattr(session_manager, "redis_client", object())
    monkeypatch.setattr(session_manager, "REDIS_CONNECTED", False)
    overview = client.get("/admin/overview", headers=headers).json()
    assert overview["session_store"] == "sqlite"


def test_session_ttl_follows_policy_timeout(client):
    admin = _admin_headers(client)
    upd = client.put(
        "/admin/policy",
        json={"admin_pin": settings.ADMIN_PIN, "session_timeout_minutes": 180},
        headers=admin,
    )
    assert upd.status_code == 200

    res = start_session(client, json={"user_id": "longttl"})
    assert res.status_code == 200
    sess = session_manager.get_session(res.json()["session_id"])
    assert sess["ttl_seconds"] == 180 * 60

    admin_res = client.post("/admin/login", json={"admin_pin": settings.ADMIN_PIN})
    payload = decode_access_token(admin_res.json()["access_token"])
    assert payload["exp"] - payload["iat"] == 180 * 60


def test_student_session_start_cannot_escalate_to_admin(client):
    register(client, "escalator")
    res = client.post(
        "/session/start",
        json={"user_id": "escalator", "password": TEST_PASSWORD, "admin_pin": settings.ADMIN_PIN},
    )
    assert res.status_code == 200
    token = res.json()["access_token"]
    assert decode_access_token(token)["role"] == "user"
    assert client.get("/admin/overview", headers={"Authorization": f"Bearer {token}"}).status_code == 403


def test_relogin_carries_over_risk_and_step_up_clears_buffers(client, fake_clock):
    import profile_service
    first = start_session(client, json={"user_id": "carryuser"})
    assert first.status_code == 200
    typist = Typist(client, first.json(), seed=5)
    for _ in range(profile_service.ENROLLMENT_WINDOWS):
        assert typist.send().status_code == 200

    fake_clock["step"] = 12.0
    for _ in range(3):
        last = typist.send(dwell=190, flight=320, n=20).json()
    assert last["security_state"] == "SUSPICIOUS"

    assert client.post("/session/end", json={"session_id": typist.sid}, headers=typist.headers).status_code == 200

    relogin = client.post("/session/start", json={"user_id": "carryuser", "password": TEST_PASSWORD})
    assert relogin.status_code == 200
    relogin_data = relogin.json()
    assert relogin_data["security_state"] == "SUSPICIOUS"
    assert relogin_data["step_up_required"] is True

    typist2 = Typist(client, relogin_data, seed=5)
    # Must escalate from SUSPICIOUS into HIGH_RISK rather than resetting to NORMAL.
    for _ in range(3):
        after = typist2.send(dwell=190, flight=320, n=20).json()
    assert after["security_state"] == "HIGH_RISK"

    verify = client.post(
        "/session/step-up/verify",
        json={"session_id": typist2.sid, "pin": TEST_PIN},
        headers=typist2.headers,
    )
    assert verify.status_code == 200
    assert verify.json()["security_state"] == "NORMAL"

    saved_sess = session_manager.get_session(typist2.sid)
    assert "dwell_buffer" not in saved_sess
    assert "flight_buffer" not in saved_sess

    # Pausing right after step-up preserves NORMAL 100.0 trust score instead of dropping to 50.0.
    empty = client.post("/session/features", json=typist2.payload([]), headers=typist2.headers)
    assert empty.status_code == 200
    assert empty.json()["status"] == "insufficient_data"
    assert empty.json()["trust_score"] == 100.0

    third = client.post("/session/start", json={"user_id": "carryuser", "password": TEST_PASSWORD})
    assert third.status_code == 200
    assert third.json()["security_state"] == "NORMAL"
    assert third.json()["step_up_required"] is False


def test_step_up_lockout_updates_metrics_and_explanations(client):
    admin = _admin_headers(client)
    client.put("/admin/policy", json={"admin_pin": settings.ADMIN_PIN, "max_step_up_failures": 2}, headers=admin)

    t = Typist(client, start_session(client, json={"user_id": "stepuplocker"}).json())
    before_locks = metrics_collector.session_locks

    r1 = client.post("/session/step-up/verify", json={"session_id": t.sid, "pin": "0000"}, headers=t.headers)
    assert r1.status_code == 401
    r2 = client.post("/session/step-up/verify", json={"session_id": t.sid, "pin": "0000"}, headers=t.headers)
    assert r2.status_code == 423
    assert metrics_collector.session_locks == before_locks + 1

    detail = client.get(f"/admin/sessions/{t.sid}", headers=admin).json()
    assert detail["security_state"] == "LOCKED"
    assert any("failed step-up attempts" in exp for exp in detail["explanations"])


def test_admin_login_bruteforce_lockout(client):
    admin = _admin_headers(client)
    client.put("/admin/policy", json={"admin_pin": settings.ADMIN_PIN, "max_failed_logins": 3}, headers=admin)

    for _ in range(3):
        bad = client.post("/admin/login", json={"admin_pin": "wrong"})
        assert bad.status_code == 403

    app.state.limiter.reset()
    blocked = client.post("/admin/login", json={"admin_pin": settings.ADMIN_PIN})
    assert blocked.status_code == 429
    assert "Too many failed admin PIN attempts" in blocked.json()["detail"]


def test_audit_log_concurrent_writes_preserve_chain(tmp_path):
    thread_engine = create_engine(
        f"sqlite:///{tmp_path / 'audit_threads.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=thread_engine)
    ThreadSession = sessionmaker(autocommit=False, autoflush=False, bind=thread_engine)

    def worker(i: int):
        session = ThreadSession()
        try:
            record_audit_event(
                db=session,
                actor=f"worker-{i}",
                action="test_concurrent",
                target=f"target-{i}",
                result="SUCCESS",
            )
        finally:
            session.close()

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            futures = [pool.submit(worker, i) for i in range(12)]
            for fut in futures:
                fut.result()

        verify_sess = ThreadSession()
        try:
            report = verify_audit_log_chain(verify_sess)
            assert report["valid"] is True
            assert report["total_records"] == 12
        finally:
            verify_sess.close()
    finally:
        thread_engine.dispose()


def test_legacy_csv_export_neutralises_formulas(client, db_session):
    student = Student(student_id="=HYPERLINK(\"evil\",1)", name="Evil", email="evil@local")
    db_session.add(student)
    db_session.commit()
    db_session.refresh(student)

    exam = ExamSession(student_id=student.id, session_uuid="sess-csv-test")
    db_session.add(exam)
    db_session.commit()
    db_session.refresh(exam)

    db_session.add(TrustLog(
        session_id=exam.id,
        trust_score=42.0,
        decision_score=-0.2,
        avg_dwell=120.0,
        avg_flight=180.0,
        typing_speed=3.5,
        avg_mouse_velocity=15.0,
    ))
    db_session.commit()

    headers = {**_admin_headers(client), "X-Admin-PIN": settings.ADMIN_PIN}
    resp = client.get("/session/export/csv", headers=headers)
    assert resp.status_code == 200
    rows = list(csv.reader(io.StringIO(resp.text)))
    assert len(rows[1]) == 8  # comma inside student_id stayed quoted in one column
    assert rows[1][1] == "'=HYPERLINK(\"evil\",1)"
    assert rows[1][2] == str(exam.id)


def test_retention_cleanup_endpoint_requires_pin_and_audits(client, db_session):
    admin = _admin_headers(client)
    assert client.post("/admin/retention/clean", headers=admin).status_code == 403

    ok = client.post(
        "/admin/retention/clean",
        headers={**admin, "X-Admin-PIN": settings.ADMIN_PIN},
    )
    assert ok.status_code == 200
    assert ok.json()["status"] == "success"
    audit = db_session.query(AuditLog).filter_by(action="retention_cleanup", result="SUCCESS").one()
    assert audit.actor == "admin"


def test_prometheus_metrics_preserve_distinct_session_routes_and_bound_404s(client):
    admin = _admin_headers(client)
    start_session(client, json={"user_id": "metricsuser"})
    client.get("/admin/sessions/does-not-exist-uuid", headers=admin)
    client.get("/arbitrary-scanner-probe-xyz-999")

    metrics_text = client.get("/metrics", headers=admin).text
    assert 'path="/session/start"' in metrics_text
    assert 'path="/admin/sessions/{session_id}"' in metrics_text
    assert 'path="/unmatched"' in metrics_text
    assert "arbitrary-scanner-probe-xyz-999" not in metrics_text
    assert 'path="/session/{session_id}"' not in metrics_text


def test_session_features_nonce_conflict_and_rate_limit(client):
    t = Typist(client, start_session(client, json={"user_id": "nonceracer"}).json(), seed=2)
    payload = t.payload(t.keys())

    first = client.post("/session/features", json=payload, headers=t.headers)
    second = client.post("/session/features", json=payload, headers=t.headers)
    assert [first.status_code, second.status_code] == [200, 409]

    statuses = [client.post("/session/features", json=payload, headers=t.headers).status_code for _ in range(60)]
    assert 429 in statuses


def test_legacy_7d_baseline_adapts_without_crashing(client, db_session, fake_clock):
    import json

    import crud
    import profile_service
    from db_models import BehaviorProfile, EnrollmentBuffer
    from testing_utils import TEST_PASSWORD

    # Simulate a student already enrolled BEFORE the 13D update (7D baseline vectors).
    res = start_session(client, json={"user_id": "legacy7d"})
    assert res.status_code == 200
    typist = Typist(client, res.json(), seed=4)
    student = crud.get_student(db_session, "legacy7d")

    vec7 = [110.0, 14.0, 140.0, 20.0, 4.2, 0.78, 1.0]
    vecs7 = [
        [105.0 + i * 2.0, 12.0 + i * 0.8, 134.0 + i * 2.5, 18.0 + i * 1.0, 4.1 + i * 0.06, 0.76 + i * 0.01, float(i % 2)]
        for i in range(7)
    ]
    crud.create_behavior_profile(
        db_session,
        student.id,
        avg_dwell_time=111.0,
        avg_flight_time=141.5,
        typing_speed=4.28,
        mouse_velocity=10.0,
        baseline_vectors=vecs7,
        sample_count=7,
    )

    # Matching typing must score cleanly AND keep baseline_vectors rectangular (7D) across adaptation.
    fake_clock["step"] = 12.0
    for _ in range(4):
        resp = typist.send(dwell=110, flight=140, dwell_sd=14, flight_sd=20, n=20)
        assert resp.status_code == 200
        assert resp.json()["status"] in ("success", "warning")

    db_session.expire_all()
    prof = db_session.query(BehaviorProfile).filter_by(student_id=student.id).one()
    stored = json.loads(prof.baseline_vectors)
    assert len(stored) > 7
    assert {len(v) for v in stored} == {7}

    # Dashboard behavior endpoint also reads 7D baselines cleanly.
    admin = _admin_headers(client)
    beh = client.get(f"/admin/sessions/{typist.sid}/behavior", headers=admin)
    assert beh.status_code == 200
    assert "avg_dwell_time_ms" in beh.json()["baseline"]

    # Even if a pre-existing DB somehow already had mixed 7D+13D vectors or buffers, scoring does not crash.
    prof.baseline_vectors = json.dumps([vec7] * 5 + [vec7 + [90.0, 110.0, 130.0, 110.0, 140.0, 170.0]])
    db_session.commit()
    resp2 = typist.send(dwell=110, flight=140, dwell_sd=14, flight_sd=20, n=20)
    assert resp2.status_code == 200

    # Mixed 7D + 13D enrollment buffer samples also normalize uniformly upon baseline creation.
    s2 = start_session(client, json={"user_id": "mixedbuf"}).json()
    st2 = crud.get_student(db_session, "mixedbuf")
    for _ in range(profile_service.ENROLLMENT_WINDOWS - 1):
        db_session.add(EnrollmentBuffer(
            student_id=st2.id, avg_dwell_time=110.0, avg_flight_time=140.0,
            typing_speed=4.2, mouse_velocity=0.0, feature_vector=json.dumps(vec7),
        ))
    db_session.commit()
    t2 = Typist(client, s2, seed=4)
    final_enr = t2.send(dwell=110, flight=140, dwell_sd=14, flight_sd=20, n=20)
    assert final_enr.status_code == 200
    db_session.expire_all()
    prof2 = db_session.query(BehaviorProfile).filter_by(student_id=st2.id).one()
    assert {len(v) for v in json.loads(prof2.baseline_vectors)} == {7}
    assert client.post("/session/start", json={"user_id": "legacy7d", "password": TEST_PASSWORD}).status_code == 200

