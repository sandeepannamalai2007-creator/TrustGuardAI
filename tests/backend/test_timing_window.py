"""The server computes features from raw key timings and rejects forged or replayed windows."""
import pytest
import timing_window
from db_models import AuditLog
from testing_utils import Typist, start_session

from ml.features import window_features_from_timings


@pytest.fixture
def typist(client):
    data = start_session(client, json={"user_id": "timing-user"}).json()
    return Typist(client, data, seed=11)


# ------------------------------------------------------------------ unit: feature extraction
def test_features_match_the_benchmark_definition():
    session = {"nonce_issued_at": 0.0}
    keys = [(0, 90), (200, 300), (420, 500), (650, 760), (900, 985), (1100, 1210)]
    features = timing_window.ingest(session, keys, now=5.0)

    dwells = [90, 100, 80, 110, 85, 110]
    flights = [110, 120, 150, 140, 115]  # next press minus previous release
    expected = window_features_from_timings(dwells, flights)
    for name, value in expected.items():
        assert features[name] == pytest.approx(value)
    assert features["new_keys"] == 6
    assert features["keystroke_count"] == 6


def test_overlapping_keys_use_the_latest_earlier_release():
    session = {"nonce_issued_at": 0.0}
    # Second key pressed before the first is released (fast typists roll keys).
    features = timing_window.ingest(session, [(0, 120), (80, 170), (300, 380)], now=5.0)
    # Only 300 - 170 = 130 is a real gap; the rolled key has no positive gap.
    assert features["avg_flight_time_ms"] == pytest.approx(130)


def test_buffer_keeps_last_20_keys():
    session = {"nonce_issued_at": 0.0}
    t = 0.0
    for window in range(3):
        keys = []
        for _ in range(10):
            keys.append((t, t + 100))
            t += 250
        timing_window.ingest(session, keys, now=5.0 * (window + 1))
        session["nonce_issued_at"] = 5.0 * (window + 1)
    assert len(session["dwell_buffer"]) == 20


# ------------------------------------------------------------------ API: what the server refuses
def test_client_computed_features_are_refused(typist, client):
    old_style = {"session_id": typist.sid, "nonce": typist.nonce, "avg_dwell_time_ms": 93.0,
                 "std_dwell_time_ms": 11.0, "avg_flight_time_ms": 113.0, "std_flight_time_ms": 12.0,
                 "typing_speed_cps": 4.8, "keystroke_count": 20}
    r = client.post("/session/features", json=old_style, headers=typist.headers)
    assert r.status_code == 422


def test_wrong_nonce_is_refused(typist):
    typist.nonce = "x" * 24
    assert typist.send().status_code == 409


def test_replayed_window_is_refused(typist, client):
    payload = typist.payload(typist.keys())
    first = client.post("/session/features", json=payload, headers=typist.headers)
    assert first.status_code == 200
    replay = client.post("/session/features", json=payload, headers=typist.headers)
    assert replay.status_code == 409


def test_old_keys_with_a_fresh_nonce_are_ignored(typist):
    keys = typist.keys()
    assert typist.send(keys=keys).status_code == 200
    r = typist.send(keys=keys)  # same keys again, valid nonce
    assert r.status_code == 200
    assert r.json()["status"] == "insufficient_data"


def test_release_before_press_is_refused_and_burns_the_nonce(typist, client, db_session):
    stale_nonce = typist.nonce
    r = typist.send(keys=[{"down": 500, "up": 400}, {"down": 600, "up": 700}])
    assert r.status_code == 422
    typist.nonce = stale_nonce
    assert typist.send().status_code == 409
    assert db_session.query(AuditLog).filter_by(action="implausible_timings").count() == 1


def test_more_typing_than_time_passed_is_refused(typist):
    # The fake clock moves 5 s per request; claim 12 s of typing in one window.
    keys = [{"down": 10_000 + i * 600, "up": 10_000 + i * 600 + 100} for i in range(20)]
    r = typist.send(keys=keys)
    assert r.status_code == 422
    assert "more time" in r.json()["detail"]


def test_superhuman_speed_is_refused(typist):
    keys = [{"down": 10_000 + i * 30, "up": 10_000 + i * 30 + 15} for i in range(30)]  # ~33 keys/s
    r = typist.send(keys=keys)
    assert r.status_code == 422
    assert "Faster" in r.json()["detail"]


def test_key_identity_is_never_accepted(typist, client):
    payload = typist.payload([{"down": 1, "up": 90, "key": "a"}])
    r = client.post("/session/features", json=payload, headers=typist.headers)
    assert r.status_code == 422
