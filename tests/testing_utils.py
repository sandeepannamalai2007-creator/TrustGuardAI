"""Shared helpers for the API tests (not collected as tests)."""

TEST_PASSWORD = "correct-horse-battery"
TEST_PIN = "246810"


def register(client, user_id: str, password: str = TEST_PASSWORD, pin: str = TEST_PIN):
    return client.post("/auth/register", json={"user_id": user_id, "password": password, "step_up_pin": pin})


def start_session(client, json: dict, password: str = TEST_PASSWORD):
    """Register the user (if needed) and sign in. Returns the /session/start response."""
    register(client, json["user_id"], password=password)
    return client.post("/session/start", json={**json, "password": password})
