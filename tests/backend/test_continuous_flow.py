from testing_utils import Typist, start_session

"""End-to-end continuous verification with the per-user window verifier."""
import json

import crud


def test_enroll_verify_adapt_and_escalate(client, db_session, fake_clock):
    data = start_session(client, json={"user_id": "carol"}).json()
    typist = Typist(client, data, seed=5)

    # 1. Enrollment windows build the personal baseline
    for _ in range(5):
        r = typist.send().json()
    student = crud.get_student(db_session, "carol")
    profile = crud.get_behavior_profile(db_session, student.id)
    assert profile is not None
    assert len(json.loads(profile.baseline_vectors)) == 5

    # 2. The owner keeps typing: accepted, and trusted windows extend the baseline
    for _ in range(8):
        r = typist.send().json()
        assert r["security_state"] == "NORMAL"
    assert r["trust_score"] >= 50
    assert r["plausibility_score"] is not None
    db_session.refresh(profile)
    assert len(json.loads(profile.baseline_vectors)) > 5

    # 3. Someone with a very different rhythm takes over -> escalation + step-up
    # (12 s between windows so each one fills the 20-key buffer with only their keys)
    fake_clock["step"] = 12.0
    states = []
    for _ in range(3):
        r = typist.send(dwell=190, flight=320, n=20).json()
        states.append(r["security_state"])
        assert r["trust_score"] < 50
    assert states[-1] == "SUSPICIOUS"
    assert r["step_up_required"] is True
