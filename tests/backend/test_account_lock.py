"""A locked session locks the account: signing in again can't start a fresh NORMAL session."""
from config import settings
from db_models import AuditLog, BehaviorProfile, Student
from testing_utils import TEST_PASSWORD, Typist, start_session


def _sign_in(client, user_id, password=TEST_PASSWORD):
    return client.post("/session/start", json={"user_id": user_id, "password": password})


def _enrolled_typist(client, user_id, seed=1):
    import profile_service
    t = Typist(client, start_session(client, json={"user_id": user_id}).json(), seed=seed)
    for _ in range(profile_service.ENROLLMENT_WINDOWS):
        assert t.send().status_code == 200
    return t


def _admin_headers(client):
    token = client.post("/admin/login", json={"admin_pin": settings.ADMIN_PIN}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_bot_during_enrollment_is_locked_and_not_enrolled(client, db_session):
    t = Typist(client, start_session(client, json={"user_id": "enrollbot"}).json())
    r = t.send(dwell=100, flight=100, n=20, jitter=False)
    assert r.status_code == 200
    assert r.json()["security_state"] == "LOCKED"

    # The 0 is logged so the session's trust history shows the drop...
    from db_models import ExamSession, TrustLog
    row = db_session.query(ExamSession).filter_by(session_uuid=t.sid).one()
    assert [log.trust_score for log in db_session.query(TrustLog).filter_by(session_id=row.id)] == [0.0]
    student = db_session.query(Student).filter_by(student_id="enrollbot").one()
    assert db_session.query(BehaviorProfile).filter_by(student_id=student.id).count() == 0
    assert student.review_locked_at is not None
    assert _sign_in(client, "enrollbot").status_code == 423


def test_signing_in_again_does_not_escape_a_lock(client):
    t = _enrolled_typist(client, "relogger")
    assert t.send(dwell=100, flight=100, n=20, jitter=False).json()["security_state"] == "LOCKED"

    r = _sign_in(client, "relogger")
    assert r.status_code == 423
    assert "locked for review" in r.json()["detail"]


def test_failed_step_ups_lock_the_account(client):
    t = _enrolled_typist(client, "pinguesser")
    for _ in range(2):
        client.post("/session/step-up/verify", json={"session_id": t.sid, "pin": "000000"}, headers=t.headers)
    assert _sign_in(client, "pinguesser").status_code == 423


def test_wrong_password_on_a_locked_account_still_looks_like_any_wrong_password(client):
    t = _enrolled_typist(client, "quietlock")
    t.send(dwell=100, flight=100, n=20, jitter=False)
    r = _sign_in(client, "quietlock", password="not-the-password")
    assert r.status_code == 401
    assert r.json()["detail"] == "Invalid user ID or password"


def test_admin_unlocks_the_account_by_user_id(client, db_session):
    t = _enrolled_typist(client, "reviewed")
    t.send(dwell=100, flight=100, n=20, jitter=False)
    assert _sign_in(client, "reviewed").status_code == 423

    headers = _admin_headers(client)
    bad = client.post("/admin/accounts/unlock", json={"user_id": "reviewed", "admin_pin": "0000"}, headers=headers)
    assert bad.status_code == 403
    ok = client.post("/admin/accounts/unlock", json={"user_id": "reviewed", "admin_pin": settings.ADMIN_PIN},
                     headers=headers)
    assert ok.status_code == 200
    assert _sign_in(client, "reviewed").status_code == 200
    assert db_session.query(AuditLog).filter_by(action="account_unlock", target="reviewed", result="SUCCESS").count() == 1

    again = client.post("/admin/accounts/unlock", json={"user_id": "reviewed", "admin_pin": settings.ADMIN_PIN},
                        headers=headers)
    assert again.status_code == 404


def test_session_unlock_also_unlocks_the_account(client):
    t = _enrolled_typist(client, "sessionunlock")
    t.send(dwell=100, flight=100, n=20, jitter=False)
    client.post("/session/override/unlock", json={"session_id": t.sid, "admin_pin": settings.ADMIN_PIN},
                headers=_admin_headers(client))
    assert _sign_in(client, "sessionunlock").status_code == 200


def test_students_cannot_unlock_themselves(client):
    t = _enrolled_typist(client, "selfhelp")
    t.send(dwell=100, flight=100, n=20, jitter=False)
    r = client.post("/admin/accounts/unlock", json={"user_id": "selfhelp", "admin_pin": settings.ADMIN_PIN},
                    headers=t.headers)
    assert r.status_code in (401, 403)
