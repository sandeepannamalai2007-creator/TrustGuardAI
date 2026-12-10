from testing_utils import start_session

"""Typing-signature enrollment and behavioural step-up."""
import numpy as np

from ml.features import DEFAULT_PHRASE


def _typist(seed):
    rng = np.random.default_rng(seed)
    holds = rng.uniform(70, 130, len(DEFAULT_PHRASE))
    gaps = rng.uniform(60, 260, len(DEFAULT_PHRASE) - 1)
    return holds, gaps


def _attempt(typist, rng, phrase=DEFAULT_PHRASE):
    holds, gaps = typist
    t, events = 1000.0, []
    for i, key in enumerate(phrase):
        h = holds[i] * rng.normal(1, 0.06)
        events.append({"key": key, "down": t, "up": t + h})
        if i < len(phrase) - 1:
            t += h + gaps[i] * rng.normal(1, 0.08)
    return events


def _start(client, user="alice"):
    data = start_session(client, json={"user_id": user}).json()
    return data["session_id"], {"Authorization": f"Bearer {data['access_token']}"}


def _enroll(client, sid, headers, typist, n=15, seed=0, **extra):
    rng = np.random.default_rng(seed)
    return client.post(
        "/biometrics/phrase/enroll",
        json={"session_id": sid, "attempts": [_attempt(typist, rng) for _ in range(n)], **extra},
        headers=headers,
    )


def test_status_before_and_after_enrollment(client):
    sid, h = _start(client)
    status = client.get(f"/biometrics/phrase/status?session_id={sid}", headers=h).json()
    assert status["enrolled"] is False and status["phrase"] == DEFAULT_PHRASE

    r = _enroll(client, sid, h, _typist(1))
    assert r.status_code == 200, r.text
    assert r.json()["n_samples"] == 15

    status = client.get(f"/biometrics/phrase/status?session_id={sid}", headers=h).json()
    assert status["enrolled"] is True and status["n_samples"] == 15


def test_enrollment_needs_enough_valid_attempts(client):
    sid, h = _start(client)
    r = _enroll(client, sid, h, _typist(1), n=5)
    assert r.status_code == 422

    rng = np.random.default_rng(0)
    wrong = [_attempt(_typist(1), rng, phrase="trustguarx") for _ in range(12)]
    r = client.post("/biometrics/phrase/enroll", json={"session_id": sid, "attempts": wrong}, headers=h)
    assert r.status_code == 422


def test_re_enrollment_requires_explicit_replace(client):
    sid, h = _start(client)
    assert _enroll(client, sid, h, _typist(1)).status_code == 200
    assert _enroll(client, sid, h, _typist(2)).status_code == 409
    assert _enroll(client, sid, h, _typist(2), replace=True).status_code == 200


def test_step_up_accepts_owner_and_rejects_other_typist(client):
    sid, h = _start(client)
    owner = _typist(1)
    assert _enroll(client, sid, h, owner, n=20).status_code == 200

    rng = np.random.default_rng(99)
    ok = client.post("/session/step-up/verify",
                     json={"session_id": sid, "phrase_attempts": [_attempt(owner, rng), _attempt(owner, rng)]}, headers=h)
    assert ok.status_code == 200, ok.text
    assert ok.json()["method"].startswith("typing signature")

    other = client.post("/session/step-up/verify",
                        json={"session_id": sid, "phrase_attempts": [_attempt(_typist(7), rng), _attempt(_typist(7), rng)]}, headers=h)
    assert other.status_code == 401

    legacy_single = client.post("/session/step-up/verify",
                                json={"session_id": sid, "phrase_attempt": _attempt(owner, rng)}, headers=h)
    assert legacy_single.status_code == 422


def test_step_up_phrase_without_enrollment(client):
    sid, h = _start(client)
    rng = np.random.default_rng(0)
    r = client.post("/session/step-up/verify",
                    json={"session_id": sid, "phrase_attempts": [_attempt(_typist(1), rng), _attempt(_typist(1), rng)]}, headers=h)
    assert r.status_code == 409


def test_step_up_needs_pin_or_phrase(client):
    sid, h = _start(client)
    r = client.post("/session/step-up/verify", json={"session_id": sid}, headers=h)
    assert r.status_code == 422


def test_cannot_enroll_for_another_session(client):
    sid_a, _ = _start(client, "alice")
    _, h_b = _start(client, "bob")
    r = _enroll(client, sid_a, h_b, _typist(1))
    assert r.status_code == 403


def test_confident_step_up_attempts_refine_the_template(client, db_session):
    import json

    import crud

    sid, h = _start(client, "maya")
    owner = _typist(3)
    assert _enroll(client, sid, h, owner, n=12).status_code == 200
    student = crud.get_student(db_session, "maya")
    assert crud.get_phrase_template(db_session, student.id).n_samples == 12

    rng = np.random.default_rng(42)
    accepted = 0
    for _ in range(3):
        r = client.post(
            "/session/step-up/verify",
            json={"session_id": sid, "phrase_attempts": [_attempt(owner, rng), _attempt(owner, rng)]},
            headers=h,
        )
        accepted += r.status_code == 200
    db_session.expire_all()
    row = crud.get_phrase_template(db_session, student.id)
    assert accepted >= 1
    assert 12 < row.n_samples <= 12 + 2 * accepted
    assert len(json.loads(row.samples)) == row.n_samples
