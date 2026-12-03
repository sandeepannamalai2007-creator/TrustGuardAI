"""Shared helpers for the API tests (not collected as tests)."""

TEST_PASSWORD = "correct-horse-battery"
TEST_PIN = "246810"


def register(client, user_id: str, password: str = TEST_PASSWORD, pin: str = TEST_PIN):
    return client.post("/auth/register", json={"user_id": user_id, "password": password, "step_up_pin": pin})


def start_session(client, json: dict, password: str = TEST_PASSWORD):
    """Register the user (if needed) and sign in. Returns the /session/start response."""
    register(client, json["user_id"], password=password)
    return client.post("/session/start", json={**json, "password": password})


class Typist:
    """Simulates the browser: turns target timing statistics into raw key events and
    posts them with the current one-time nonce (the server computes the features).

    The ``fake_clock`` fixture advances server time 5 s per request, so each window
    here is kept under 5 s of key activity.
    """

    def __init__(self, client, start_json: dict, seed: int = 0):
        import numpy as np

        self.client = client
        self.sid = start_json["session_id"]
        self.headers = {"Authorization": f"Bearer {start_json['access_token']}"}
        self.nonce = start_json["window_nonce"]
        self.rng = np.random.default_rng(seed)
        self.t = 1000.0  # browser clock (performance.now), ms

    def keys(self, dwell=105.0, flight=140.0, dwell_sd=24.0, flight_sd=60.0, n=None, jitter=True):
        n = n or max(6, min(20, int(4200 / (dwell + flight))))
        t = self.t + 2500.0  # a break between windows (longer than any counted flight)
        out = []
        for i in range(n):
            d = float(self.rng.normal(dwell, dwell_sd)) if jitter else dwell
            out.append({"down": round(t, 3), "up": round(t + max(d, 20.0), 3)})
            t += max(d, 20.0)
            if i < n - 1:
                f = float(self.rng.normal(flight, flight_sd)) if jitter else flight
                t += min(max(f, 5.0), 1900.0)
        self.t = t
        return out

    def payload(self, keys):
        return {"session_id": self.sid, "nonce": self.nonce, "keys": keys,
                "avg_mouse_velocity_px_s": 0.0, "click_count": 0}

    def send(self, keys=None, **stats):
        r = self.client.post("/session/features", json=self.payload(keys if keys is not None else self.keys(**stats)),
                             headers=self.headers)
        if r.status_code == 200 and r.json().get("next_nonce"):
            self.nonce = r.json()["next_nonce"]
        return r
