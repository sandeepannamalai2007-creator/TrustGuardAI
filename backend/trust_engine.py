import logging
import math
from collections import Counter

from ml.predictor import predict_trust_score

logger = logging.getLogger(__name__)

BOT_STD_THRESHOLD = 2.0
MIN_KEYSTROKES_FOR_BIOMETRICS = 5


def has_usable_biometric_signal(features: dict) -> bool:
    """
    Centralized definition of usable biometric signal across all system components.
    Requires at least MIN_KEYSTROKES_FOR_BIOMETRICS (5) AND non-zero dwell time.
    """
    if not features:
        return False
    keystroke_count = features.get("keystroke_count", 0)
    avg_dwell = features.get("avg_dwell_time_ms", 0.0)
    return keystroke_count >= MIN_KEYSTROKES_FOR_BIOMETRICS and avg_dwell > 0.0


ESCALATION_THRESHOLD = 3
DEESCALATION_THRESHOLD = 2
TRUST_THRESHOLD = 50
EWMA_ALPHA = 0.45


def looks_scripted(features: dict) -> bool:
    """Near-zero timing variance: no person holds every key for the same time."""
    return has_usable_biometric_signal(features) and (
        features.get("std_dwell_time_ms", 0.0) < BOT_STD_THRESHOLD
        or features.get("std_flight_time_ms", 0.0) < BOT_STD_THRESHOLD
    )


def calculate_shannon_entropy(val_list):
    """
    Computes Shannon entropy (in bits) of a list of timing values.
    Low entropy (< 0.5) indicates highly repetitive automated script signals.
    """
    if not val_list or len(val_list) < 2:
        return 1.0
    rounded = [round(v, 1) for v in val_list]
    counts = Counter(rounded)
    total = len(rounded)
    entropy = -sum((cnt / total) * math.log2(cnt / total) for cnt in counts.values())
    return entropy


def calculate_trust_score(
    features,
    similarity_score=100
):
    """
    Final trust score for one window.

    Identity is decided by the user's own profile: ``similarity_score`` comes from
    the per-user verifier (profile_matcher.compare_with_profile). A global model
    trained on everyone's typing cannot tell users apart - on the CMU benchmark it
    scored ~47% EER versus ~18% for the 13D per-user model, and blending it in only
    made results worse (ml/benchmark.py) - so it no longer contributes here.

    On top of that, zero-variance timing (scripted input) is rejected outright and
    low timing entropy is penalised.
    """
    entropy_penalty = 1.0

    if has_usable_biometric_signal(features):
        std_dwell = features.get("std_dwell_time_ms", 0.0)
        std_flight = features.get("std_flight_time_ms", 0.0)
        avg_dwell = features.get("avg_dwell_time_ms", 0.0)
        avg_flight = features.get("avg_flight_time_ms", 0.0)

        if looks_scripted(features):
            logger.warning(f"[SECURITY ALERT] Synthetic bot detected! std_dwell={std_dwell:.2f}ms, std_flight={std_flight:.2f}ms")
            return 0.0

        timing_vector = [avg_dwell, std_dwell, avg_flight, std_flight]
        entropy_val = calculate_shannon_entropy(timing_vector)
        if entropy_val < 0.5:
            entropy_penalty = max(0.5, entropy_val)
            logger.warning(f"[SECURITY ALERT] Low Shannon entropy detected: {entropy_val:.3f}")

    score = round(float(similarity_score) * entropy_penalty, 2)
    if has_usable_biometric_signal(features):
        return max(0.01, score)
    return score


def global_plausibility(features) -> float | None:
    """Global Isolation Forest score (0-100), reported for monitoring only.

    It answers "does this look like ordinary human typing?" and is shown on the
    dashboard, but it does not affect the trust score or security state.
    """
    from ml.predictor import MLModelUnavailableException

    try:
        return float(predict_trust_score(features))
    except MLModelUnavailableException as e:
        logger.warning(f"[MONITORING] Global plausibility model unavailable ({e}).")
        return None




def update_security_state(
    session: dict,
    trust_score: float,
    adaptive_threshold: float = TRUST_THRESHOLD,
    escalate_after: int = ESCALATION_THRESHOLD,
    deescalate_after: int = DEESCALATION_THRESHOLD,
    ewma_alpha: float = EWMA_ALPHA,
) -> str:
    """
    Enforces security state transitions with seeded EWMA smoothing & hysteresis:
    NORMAL -> SUSPICIOUS -> HIGH_RISK -> LOCKED

    - Exponentially smoothed trust prevents a single lucky window from wiping an impostor's
      low-trust streak while still forgiving isolated genuine typing pauses.
    - Escalation after `escalate_after` low smoothed windows; de-escalation after `deescalate_after`.
    - Bot detections (trust score == 0.0) trigger immediate LOCK.
    - LOCKED state requires manual override/reset and cannot recover.
    """
    current_state = session.get("security_state", "NORMAL")
    if current_state == "LOCKED":
        return "LOCKED"

    low_trust_count = session.get("low_trust_count", 0)
    high_trust_count = session.get("high_trust_count", 0)

    # Bot detection triggers immediate LOCK
    if trust_score <= 1e-6:
        session["security_state"] = "LOCKED"
        session["low_trust_count"] = 0
        session["high_trust_count"] = 0
        session["trust_ewma"] = 0.0
        return "LOCKED"

    prev_ewma = session.get("trust_ewma")
    ewma = float(trust_score) if prev_ewma is None else (ewma_alpha * float(trust_score) + (1.0 - ewma_alpha) * float(prev_ewma))
    session["trust_ewma"] = round(ewma, 3)

    threshold = adaptive_threshold if adaptive_threshold is not None else TRUST_THRESHOLD

    if session.get("step_up_flagged"):
        # Failed typing-signature checks hand the decision to a proctor: passive
        # windows neither auto-lock a struggling genuine student nor clear the flag.
        if ewma < threshold:
            low_trust_count += 1
            high_trust_count = 0
        else:
            high_trust_count += 1
            low_trust_count = 0
        session["security_state"] = "HIGH_RISK"
        session["low_trust_count"] = low_trust_count
        session["high_trust_count"] = high_trust_count
        return "HIGH_RISK"

    if ewma < threshold:
        low_trust_count += 1
        high_trust_count = 0

        if low_trust_count >= escalate_after:
            old_state = current_state
            if current_state == "NORMAL":
                current_state = "SUSPICIOUS"
            elif current_state == "SUSPICIOUS":
                current_state = "HIGH_RISK"
            elif current_state == "HIGH_RISK":
                current_state = "LOCKED"
            low_trust_count = 0
            if current_state != old_state:
                session["step_up_completed"] = False
    else:
        high_trust_count += 1
        low_trust_count = 0

        if high_trust_count >= deescalate_after and current_state != "NORMAL":
            if current_state == "HIGH_RISK":
                current_state = "SUSPICIOUS"
            elif current_state == "SUSPICIOUS":
                current_state = "NORMAL"
                session["step_up_completed"] = False
            # Only reset after an actual de-escalation; in NORMAL the streak keeps
            # growing, which is what the profile poisoning shield relies on.
            high_trust_count = 0

    session["security_state"] = current_state
    session["low_trust_count"] = low_trust_count
    session["high_trust_count"] = high_trust_count
    return current_state




def is_step_up_required(session: dict) -> bool:
    """
    Returns True if current security state requires Step-Up Re-Authentication challenge
    before de-escalating or escalating further (unless already flagged for proctor review).
    """
    state = session.get("security_state", "NORMAL")
    step_up_done = session.get("step_up_completed", False)
    return state in ("SUSPICIOUS", "HIGH_RISK") and not step_up_done and not session.get("step_up_flagged", False)
