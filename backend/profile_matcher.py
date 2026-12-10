"""Per-user behavioural profile comparison (free-text window verifier)."""
import math

import crud
import numpy as np
from db_models import BehaviorProfile
from sqlalchemy.orm import Session

from ml import verifier
from ml.features import WINDOW_FEATURES, window_vector


def compare_with_profile(
    db: Session,
    profile: BehaviorProfile,
    avg_dwell_time: float = 0.0,
    avg_flight_time: float = 0.0,
    typing_speed: float = 0.0,
    mouse_velocity: float = 0.0,
    std_dwell_time: float = 0.0,
    std_flight_time: float = 0.0,
    pause_count: float = 0.0,
    features_dict: dict | None = None
):
    """
    Compare the current window with the user's own baseline.

    Uses the per-user scaled-Manhattan verifier (ml/verifier.py) built from the
    window vectors stored on the profile (enrollment windows + later trusted
    windows). Returns ``(similarity 0-100, explanation strings)``; 50 is the
    verifier's accept/reject boundary.
    """
    if features_dict is None:
        features_dict = {
            "avg_dwell_time_ms": avg_dwell_time,
            "std_dwell_time_ms": std_dwell_time,
            "avg_flight_time_ms": avg_flight_time,
            "std_flight_time_ms": std_flight_time,
            "typing_speed_cps": typing_speed,
            "pause_frequency": pause_count,
        }
    x = window_vector(features_dict)

    vectors = crud.get_baseline_vectors(profile)
    if vectors:
        dim = min(len(v) for v in vectors)
        if dim >= 7 and any(len(v) != dim for v in vectors):
            vectors = [[float(val) for val in v[:dim]] for v in vectors]
    if len(vectors) >= verifier.MIN_ENROLLMENT_SAMPLES and 7 <= len(vectors[0]) <= len(x):
        dim = len(vectors[0])
        sample_x = x[:dim]
        if dim <= len(verifier.WINDOW_PRIOR_SCALE):
            template = verifier.fit(
                vectors,
                margin=verifier.WINDOW_MARGIN,
                prior_scale=verifier.WINDOW_PRIOR_SCALE[:dim],
                prior_weight=verifier.WINDOW_PRIOR_WEIGHT,
            )
        else:
            template = verifier.fit(vectors, margin=verifier.WINDOW_MARGIN)
        score = verifier.similarity(template, sample_x)
        explanations = [f"Most different from your baseline -> {e}" for e in verifier.explain(template, sample_x, WINDOW_FEATURES[:dim])]
        return round(score, 2), explanations

    return _legacy_compare(profile, x[:7])


# Typical spread of each window feature, used only for profiles created before
# per-user baselines were stored (no baseline_vectors yet).
_LEGACY_STDS = np.array([20.0, 5.0, 40.0, 10.0, 1.5, 0.5, 1.0])


def _legacy_compare(profile: BehaviorProfile, x: np.ndarray):
    avg_d = profile.avg_dwell_time if profile.avg_dwell_time and profile.avg_dwell_time > 0 else 110.0
    avg_f = profile.avg_flight_time if profile.avg_flight_time and profile.avg_flight_time > 0 else 140.0
    spd = profile.typing_speed if profile.typing_speed and profile.typing_speed > 0 else 4.5
    mu = np.array([avg_d, 10.0, avg_f, 20.0, spd, avg_d / (avg_f + 1e-5), 0.0])
    # Only compare the features the legacy profile actually stored.
    used = [0, 2, 4, 5]
    z = np.abs(x[used] - mu[used]) / _LEGACY_STDS[used]
    score = math.exp(-float(np.sqrt(np.sum(z ** 2))) / 4.0) * 100.0
    explanations = [
        f"{WINDOW_FEATURES[i]}: {x[i]:.1f} vs baseline {mu[i]:.1f}" for i in used
    ] + ["Legacy profile without stored baseline windows - re-enroll for personal verification."]
    return round(score, 2), explanations



def compute_adaptive_threshold(db: Session, profile: BehaviorProfile) -> float:
    """
    Computes a personalized adaptive security threshold (35.0% to 65.0%)
    based on multimodal profile stability across dwell, flight, speed, and mouse velocity variance.
    - Highly consistent multimodal behavior -> tighter threshold (~60%)
    - Variable behavior -> broader threshold (~40%)
    """
    if not profile or not profile.student_id:
        return 50.0

    history = crud.get_student_feature_history(db, profile.student_id)
    if len(history) < 5:
        return 50.0

    dwell_vals = [log.avg_dwell for log in history if log.avg_dwell > 0]
    flight_vals = [log.avg_flight for log in history if log.avg_flight > 0]
    speed_vals = [log.typing_speed for log in history if log.typing_speed > 0]
    mouse_vals = [log.avg_mouse_velocity for log in history if log.avg_mouse_velocity > 0]

    if len(dwell_vals) < 3 or len(flight_vals) < 3:
        return 50.0

    # Calculate normalized standard deviations per modality
    std_dwell = float(np.std(dwell_vals)) / 20.0
    std_flight = float(np.std(flight_vals)) / 40.0
    std_speed = (float(np.std(speed_vals)) / 1.5) if len(speed_vals) >= 3 else 0.5
    std_mouse = (float(np.std(mouse_vals)) / 50.0) if len(mouse_vals) >= 3 else 0.5

    # Combined multimodal instability penalty
    multimodal_instability = (std_dwell + std_flight + std_speed + std_mouse) / 4.0

    # Base threshold starts at 60.0, scales down up to 20 points based on multimodal variance
    adaptive_t = 60.0 - (15.0 * min(multimodal_instability, 1.5))
    return round(max(35.0, min(65.0, adaptive_t)), 1)