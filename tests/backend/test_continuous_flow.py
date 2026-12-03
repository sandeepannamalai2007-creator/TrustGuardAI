from testing_utils import start_session

"""End-to-end continuous verification with the per-user window verifier."""
import json

import crud
import numpy as np


def _window(sid, rng, dwell=105.0, flight=140.0, speed=4.6):
    return {
        "session_id": sid,
        "avg_dwell_time_ms": dwell + rng.normal(0, 3),
        "std_dwell_time_ms": 24 + rng.normal(0, 2),
        "avg_flight_time_ms": flight + rng.normal(0, 6),
        "std_flight_time_ms": 65 + rng.normal(0, 4),
        "typing_speed_cps": speed + rng.normal(0, 0.15),
        "pause_frequency": 3.0 + rng.normal(0, 0.3),
        "avg_mouse_velocity_px_s": 0.0,
        "click_count": 0,
        "keystroke_count": 20,
        "session_duration_s": 30.0,
    }


def test_enroll_verify_adapt_and_escalate(client, db_session):
    data = start_session(client, json={"user_id": "carol"}).json()
    sid, h = data["session_id"], {"Authorization": f"Bearer {data['access_token']}"}
    rng = np.random.default_rng(5)

    # 1. Enrollment windows build the personal baseline
    for _ in range(5):
        r = client.post("/session/features", json=_window(sid, rng), headers=h).json()
    student = crud.get_student(db_session, "carol")
    profile = crud.get_behavior_profile(db_session, student.id)
    assert profile is not None
    assert len(json.loads(profile.baseline_vectors)) == 5

    # 2. The owner keeps typing: accepted, and trusted windows extend the baseline
    for _ in range(8):
        r = client.post("/session/features", json=_window(sid, rng), headers=h).json()
        assert r["security_state"] == "NORMAL"
    assert r["trust_score"] >= 50
    assert r["plausibility_score"] is not None
    db_session.refresh(profile)
    assert len(json.loads(profile.baseline_vectors)) > 5

    # 3. Someone with a very different rhythm takes over -> escalation + step-up
    states = []
    for _ in range(3):
        r = client.post("/session/features", json=_window(sid, rng, dwell=190, flight=320, speed=2.4), headers=h).json()
        states.append(r["security_state"])
        assert r["trust_score"] < 50
    assert states[-1] == "SUSPICIOUS"
    assert r["step_up_required"] is True
