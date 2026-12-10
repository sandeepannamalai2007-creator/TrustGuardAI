from testing_utils import Typist, start_session


def test_api_session_flow(client):
    # 1. Start session: the response carries the first one-time window nonce
    response = start_session(client, json={"user_id": "TestStudent", "demo_mode": True})
    assert response.status_code == 200
    data = response.json()
    assert data["session_id"] and data["access_token"] and data["window_nonce"]
    typist = Typist(client, data, seed=1)

    # 2. Raw key timings - the first ENROLLMENT_WINDOWS windows build the baseline
    import profile_service
    r = typist.send(dwell=120, flight=150, dwell_sd=30, flight_sd=40)
    assert r.status_code == 200
    assert r.json()["status"] == "enrolling"
    for _ in range(profile_service.ENROLLMENT_WINDOWS - 1):
        r = typist.send(dwell=120, flight=150, dwell_sd=30, flight_sd=40)
        assert r.status_code == 200
    assert r.json()["status"] == "success"
    assert r.json()["trust_score"] > 0

    # 3. A window with no new keys (the user paused) is not scored
    r = typist.send(keys=[])
    assert r.status_code == 200
    assert r.json()["status"] == "insufficient_data"

    # 4. No bearer token -> 401
    assert client.post("/session/features", json=typist.payload([])).status_code == 401

    # 5. A script with constant timing fills the 20-key buffer -> bot -> LOCKED
    r = typist.send(dwell=100, flight=100, n=20, jitter=False)
    assert r.status_code == 200
    assert r.json()["trust_score"] <= 1e-6
    assert r.json()["security_state"] == "LOCKED"
