import json
import logging
import os

import joblib
import numpy as np

try:
    from ml.features import window_vector
except ImportError:  # executed from inside ml/
    from features import window_vector

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(BASE_DIR, "model.pkl")
SCALER_PATH = os.path.join(BASE_DIR, "scaler.pkl")
CALIBRATION_PATH = os.path.join(BASE_DIR, "calibration.json")
METADATA_PATH = os.path.join(BASE_DIR, "model_metadata.json")

model = None
scaler = None
calibration_p_min = -0.20
calibration_p_max = 0.10
feature_indices = [0, 1, 2, 3, 4, 5, 6]


def reload_model():
    """Load the global plausibility model (Isolation Forest), scaler, calibration and metadata."""
    global model, scaler, calibration_p_min, calibration_p_max, feature_indices

    if not os.path.exists(MODEL_PATH):
        raise FileNotFoundError(f"Production model not found: {MODEL_PATH}")
    if not os.path.exists(SCALER_PATH):
        raise FileNotFoundError(f"Production scaler not found: {SCALER_PATH}")

    model = joblib.load(MODEL_PATH)
    scaler = joblib.load(SCALER_PATH)
    logger.info("Production Isolation Forest and StandardScaler loaded successfully.")

    if os.path.exists(CALIBRATION_PATH):
        try:
            with open(CALIBRATION_PATH, "r", encoding="utf-8") as f:
                cal_data = json.load(f)
            calibration_p_min = float(cal_data.get("p_min", -0.20))
            calibration_p_max = float(cal_data.get("p_max", 0.10))
            logger.info(
                "Empirical calibration loaded: p_min=%.4f, p_max=%.4f",
                calibration_p_min,
                calibration_p_max,
            )
        except (OSError, ValueError, TypeError) as e:
            logger.warning("Failed to load calibration parameters (%s). Using defaults.", e)

    if os.path.exists(METADATA_PATH):
        try:
            with open(METADATA_PATH, "r", encoding="utf-8") as f:
                meta = json.load(f)
            feature_indices = [int(i) for i in meta.get("feature_indices", feature_indices)]
            logger.info(
                "Global plausibility model loaded: version='%s', features='%s'",
                meta.get("model_version"),
                meta.get("feature_variant"),
            )
        except (OSError, ValueError, TypeError) as e:
            logger.warning("Failed to load model metadata (%s). Using defaults.", e)


try:
    reload_model()
except (OSError, FileNotFoundError, ValueError, TypeError) as e:
    logger.error("Failed to load ML model artifacts: %s", e)


class MLModelUnavailableException(Exception):
    """Raised when the ML inference model or scaler is unavailable."""


def predict_trust_score(features: dict) -> int:
    """Global plausibility score from 0 to 100.

    The Isolation Forest is trained on everyone's typing, so it answers "does this
    look like plausible human typing?" - NOT "is this the enrolled user?". Identity
    is decided by the per-user verifier (ml/verifier.py); this score is reported
    for monitoring only (blending it into the trust score made results worse, see
    ml/benchmark.py).
    """
    if model is None or scaler is None:
        logger.warning("[SECURITY DEGRADED] ML model or scaler unavailable; failing closed.")
        raise MLModelUnavailableException("ML inference model unavailable.")

    try:
        all_features = window_vector(features)
        input_data = np.asarray([[all_features[idx] for idx in feature_indices]], dtype=float)
        scaled_data = scaler.transform(input_data)
        raw_score = float(model.decision_function(scaled_data)[0])
        return _decision_score_to_trust_score(raw_score)

    except (ValueError, KeyError, AttributeError, TypeError, IndexError) as e:
        logger.error("Error predicting trust score: %s", e)
        raise MLModelUnavailableException(f"ML inference error: {e}") from e


def _decision_score_to_trust_score(decision_score: float) -> int:
    """Map the calibrated Isolation Forest decision score to 0-100."""
    scale = max(calibration_p_max - calibration_p_min, 1e-4)
    raw_trust = ((decision_score - calibration_p_min) / scale) * 100.0
    return max(0, min(100, round(raw_trust)))


def _fallback_trust_score(features: dict) -> int:
    """Legacy rule-based fallback retained for tests/backward compatibility."""
    dwell = features.get("avg_dwell_time_ms", 100.0)
    std_dwell = features.get("std_dwell_time_ms", 10.0)
    flight = features.get("avg_flight_time_ms", 150.0)
    std_flight = features.get("std_flight_time_ms", 15.0)

    score = 100.0
    if std_dwell <= 0.0 and std_flight <= 0.0:
        score -= 80.0
    if dwell < 40.0 or dwell > 400.0:
        score -= 30.0
    if flight < 10.0 or flight > 800.0:
        score -= 30.0
    return max(0, min(100, round(score)))
