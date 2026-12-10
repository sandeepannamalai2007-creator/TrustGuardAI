from fastapi.testclient import TestClient
from main import app, settings
from testing_utils import TEST_PIN, Typist, start_session

client = TestClient(app)

def test_e2e_full_session_flow():
    """
    End-to-End Integration Test:
    1. Start a monitored student session (/session/start) & get JWT Bearer token
    2. Post biometric features (/session/features) with Bearer token header
    3. Verify unauthenticated call to /session/features is rejected with 401
    4. Authenticate as admin (/admin/login) and fetch security audit history (/session/history)
    5. Trigger step-up verification (/session/step-up/verify) with student JWT + PIN
    """
    # Step 1: Start Session as student
    start_resp = start_session(client, json={
        "user_id": "IntegrationStudent",
        "demo_mode": True,
    })
    assert start_resp.status_code == 200
    start_data = start_resp.json()
    session_id = start_data["session_id"]
    access_token = start_data["access_token"]
    assert session_id is not None
    assert access_token is not None

    # Step 2: Post raw key timings with the Bearer token (ENROLLMENT_WINDOWS + 1 -> enrolled and scored)
    import profile_service
    headers = {"Authorization": f"Bearer {access_token}"}
    typist = Typist(client, start_data, seed=3)
    for _ in range(profile_service.ENROLLMENT_WINDOWS + 1):
        feat_resp = typist.send(dwell=110, flight=140, dwell_sd=14, flight_sd=18)
        assert feat_resp.status_code == 200

    feat_data = feat_resp.json()
    assert feat_data["status"] in ("success", "warning")
    assert "trust_score" in feat_data
    assert "security_state" in feat_data

    # Step 3: Verify Unauthenticated Request Rejection (401)
    unauth_resp = client.post("/session/features", json=typist.payload([]))
    assert unauth_resp.status_code == 401

    # Step 4: Verify Admin Audit Ledger (GET /session/history with Admin JWT + Admin PIN)
    admin_login = client.post("/admin/login", json={"admin_pin": settings.ADMIN_PIN})
    assert admin_login.status_code == 200
    admin_headers = {
        "X-Admin-PIN": settings.ADMIN_PIN,
        "Authorization": f"Bearer {admin_login.json()['access_token']}",
    }
    history_resp = client.get("/session/history", headers=admin_headers)
    assert history_resp.status_code == 200
    logs = history_resp.json()
    assert isinstance(logs, list)
    assert len(logs) > 0

    # Step 5: Verify Step-Up Re-Authentication (/session/step-up/verify with JWT + PIN)
    stepup_resp = client.post(
        "/session/step-up/verify",
        json={"session_id": session_id, "pin": TEST_PIN},
        headers=headers
    )
    assert stepup_resp.status_code == 200
    assert stepup_resp.json()["security_state"] == "NORMAL"
