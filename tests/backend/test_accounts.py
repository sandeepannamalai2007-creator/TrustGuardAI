"""Accounts: registration, password sign-in and the personal step-up PIN."""
import crud
from session_manager import get_session
from testing_utils import TEST_PASSWORD, TEST_PIN, register, start_session


def _login(client, user, password=TEST_PASSWORD):
    return client.post("/session/start", json={"user_id": user, "password": password})


def _auth(resp):
    data = resp.json()
    return data["session_id"], {"Authorization": f"Bearer {data['access_token']}"}


def test_register_then_sign_in(client, db_session):
    assert register(client, "dana").status_code == 201
    r = _login(client, "dana")
    assert r.status_code == 200
    assert r.json()["access_token"]

    # credentials are stored as salted scrypt hashes, never in plain text
    student = crud.get_student(db_session, "dana")
    assert student.password_hash.startswith("scrypt$") and TEST_PASSWORD not in student.password_hash
    assert student.pin_hash.startswith("scrypt$") and student.pin_hash != crud.get_student(db_session, "dana").password_hash


def test_wrong_password_and_unknown_user_look_identical(client):
    register(client, "erin")
    wrong = _login(client, "erin", "not-the-password")
    unknown = _login(client, "nobody-here", "whatever-password")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "Invalid user ID or password"}


def test_registration_rules(client):
    assert register(client, "frank").status_code == 201
    assert register(client, "frank").status_code == 409                       # taken
    assert register(client, "gina", password="short").status_code == 422      # < 8 chars
    assert register(client, "gina", pin="12ab").status_code == 422            # PIN must be 4-8 digits
    assert register(client, "gina", pin="123").status_code == 422
    assert register(client, "has space").status_code == 422                   # unsafe user ID
    assert register(client, "henry-the-8th", password="Henry-The-8th").status_code == 422


def test_legacy_account_without_password_can_be_claimed_once(client, db_session):
    crud.create_student(db_session, student_id="legacy_user", name="legacy_user", email="legacy@trustguard.local")
    assert _login(client, "legacy_user", "anything-at-all").status_code == 401   # no password yet -> no access
    assert register(client, "legacy_user").status_code == 201
    assert register(client, "legacy_user").status_code == 409
    assert _login(client, "legacy_user").status_code == 200


def test_step_up_uses_the_users_own_pin(client):
    sid, h = _auth(start_session(client, {"user_id": "ivan"}))
    register(client, "judy", pin="975310")

    assert client.post("/session/step-up/verify", json={"session_id": sid, "pin": "975310"}, headers=h).status_code == 401
    ok = client.post("/session/step-up/verify", json={"session_id": sid, "pin": TEST_PIN}, headers=h)
    assert ok.status_code == 200 and ok.json()["method"] == "PIN"


def test_repeated_wrong_step_up_locks_the_workstation(client):
    sid, h = _auth(start_session(client, {"user_id": "kate"}))
    codes = [client.post("/session/step-up/verify", json={"session_id": sid, "pin": "000000"}, headers=h).status_code
             for _ in range(5)]
    assert codes == [401, 401, 401, 401, 423]

    assert get_session(sid)["security_state"] == "LOCKED"

    # once locked, even the right PIN is refused - an administrator has to unlock
    from main import app
    app.state.limiter.reset()   # (the 5/minute rate limit would otherwise answer 429 first)
    r = client.post("/session/step-up/verify", json={"session_id": sid, "pin": TEST_PIN}, headers=h)
    assert r.status_code == 423


def test_account_locks_after_repeated_wrong_passwords(client, db_session):
    register(client, "lena")
    from main import app
    codes = []
    for _ in range(5):
        app.state.limiter.reset()  # isolate the per-account lock from the per-IP rate limit
        codes.append(_login(client, "lena", "wrong-password-x").status_code)
    assert codes == [401] * 5

    app.state.limiter.reset()
    locked = _login(client, "lena")          # even the right password is refused while locked
    assert locked.status_code == 429
    assert "Try again in" in locked.json()["detail"]

    # once the lock expires, the right password works and the counter resets
    student = crud.get_student(db_session, "lena")
    student.locked_until = None
    db_session.commit()
    app.state.limiter.reset()
    assert _login(client, "lena").status_code == 200
    db_session.refresh(student)
    assert student.failed_logins == 0
