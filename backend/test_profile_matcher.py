import json
from unittest.mock import Mock

import numpy as np

from backend.profile_matcher import compare_with_profile


class MockProfile:
    def __init__(self, baseline_vectors=None):
        self.student_id = "test_student"
        self.avg_dwell_time = 100.0
        self.avg_flight_time = 120.0
        self.typing_speed = 5.0
        self.mouse_velocity = 200.0
        self.baseline_vectors = json.dumps(baseline_vectors) if baseline_vectors else None


def _window(dwell, flight, speed, rng):
    return {
        "avg_dwell_time_ms": dwell + rng.normal(0, 4),
        "std_dwell_time_ms": 22 + rng.normal(0, 2),
        "avg_flight_time_ms": flight + rng.normal(0, 8),
        "std_flight_time_ms": 60 + rng.normal(0, 5),
        "typing_speed_cps": speed + rng.normal(0, 0.2),
        "pause_frequency": 3 + rng.normal(0, 0.5),
    }


def _vec(w):
    return [w["avg_dwell_time_ms"], w["std_dwell_time_ms"], w["avg_flight_time_ms"], w["std_flight_time_ms"],
            w["typing_speed_cps"], w["avg_dwell_time_ms"] / (w["avg_flight_time_ms"] + 1e-5), w["pause_frequency"]]


def test_legacy_profile_without_baseline_vectors():
    score, explanations = compare_with_profile(
        Mock(), MockProfile(),
        avg_dwell_time=100.0, avg_flight_time=120.0, typing_speed=5.0,
    )
    assert score == 100.0
    assert any("re-enroll" in e for e in explanations)


def test_personal_verifier_separates_users():
    rng = np.random.default_rng(0)
    baseline = [_vec(_window(100, 120, 5.0, rng)) for _ in range(10)]
    profile = MockProfile(baseline)

    genuine, explanations = compare_with_profile(Mock(), profile, features_dict=_window(100, 120, 5.0, rng))
    impostor, _ = compare_with_profile(Mock(), profile, features_dict=_window(160, 260, 3.0, rng))

    assert genuine >= 50.0
    assert impostor < 50.0
    assert len(explanations) == 3
    assert all("baseline" in e for e in explanations)
