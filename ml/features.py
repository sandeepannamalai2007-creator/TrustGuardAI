"""Single source of truth for TrustGuard's behavioural features.

Two kinds of feature vectors are used:

* **Window features (13D)** - summary and quantile statistics of the free-text typing
  the browser collects during a session window (indices 0..6 match the original 7D
  mean/std/speed/ratio/pause vector used by the monitoring plausibility model, and
  indices 7..12 add dwell and flight 10th/50th/90th percentiles for personal matching).
  The same function builds them for the CMU dataset and for live API requests, so
  training, benchmarking, and production inference always see identically defined inputs.

* **Phrase features** - the raw timing of one attempt at typing a fixed phrase:
  hold time of every key, plus key-down->key-down (DD) and key-up->key-down (UD)
  latency of every consecutive key pair. This is the representation used by the
  CMU benchmark and is far more identifying than window averages, so it is used
  for enrollment and step-up verification.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

WINDOW_FEATURES = [
    "avg_dwell_time_ms",
    "std_dwell_time_ms",
    "avg_flight_time_ms",
    "std_flight_time_ms",
    "typing_speed_cps",
    "dwell_flight_ratio",
    "pause_frequency",
    "dwell_q10_ms",
    "dwell_q50_ms",
    "dwell_q90_ms",
    "flight_q10_ms",
    "flight_q50_ms",
    "flight_q90_ms",
]
PLAUSIBILITY_FEATURES = WINDOW_FEATURES[:7]

# A key-up -> key-down gap longer than this counts as a pause.
PAUSE_THRESHOLD_MS = 200.0
# Pauses are expressed per 10 key transitions so short and long windows are comparable
# (the CMU phrase has exactly 10 transitions including Return).
PAUSE_UNIT = 10.0

# Phrase used for enrollment / step-up. Lower-case, no Shift, so every attempt has
# exactly len(phrase) keys.
DEFAULT_PHRASE = "trustguard"


# --------------------------------------------------------------------------- window
def window_vector(features: dict) -> np.ndarray:
    """13D window vector from an API feature payload (all times in ms)."""
    avg_d = float(features.get("avg_dwell_time_ms", 0.0))
    std_d = float(features.get("std_dwell_time_ms", 0.0))
    avg_f = float(features.get("avg_flight_time_ms", 0.0))
    std_f = float(features.get("std_flight_time_ms", 0.0))
    speed = float(features.get("typing_speed_cps", 0.0))
    pause = float(features.get("pause_frequency", 0.0))
    ratio = avg_d / (avg_f + 1e-5)
    d_q10 = float(features.get("dwell_q10_ms", avg_d))
    d_q50 = float(features.get("dwell_q50_ms", avg_d))
    d_q90 = float(features.get("dwell_q90_ms", avg_d))
    f_q10 = float(features.get("flight_q10_ms", avg_f))
    f_q50 = float(features.get("flight_q50_ms", avg_f))
    f_q90 = float(features.get("flight_q90_ms", avg_f))
    return np.array(
        [avg_d, std_d, avg_f, std_f, speed, ratio, pause, d_q10, d_q50, d_q90, f_q10, f_q50, f_q90],
        dtype=float,
    )


def window_features_from_timings(dwells_ms, flights_ms) -> dict:
    """Window features from raw per-key timings (mirrors frontend/modules/capture.js)."""
    d = np.asarray(dwells_ms, dtype=float)
    f = np.asarray(flights_ms, dtype=float)
    active_s = (d.sum() + f.sum()) / 1000.0
    d_q10, d_q50, d_q90 = np.percentile(d, [10, 50, 90]) if d.size else (0.0, 0.0, 0.0)
    f_q10, f_q50, f_q90 = np.percentile(f, [10, 50, 90]) if f.size else (0.0, 0.0, 0.0)
    return {
        "avg_dwell_time_ms": float(d.mean()) if d.size else 0.0,
        "std_dwell_time_ms": float(d.std(ddof=1)) if d.size > 1 else 0.0,
        "avg_flight_time_ms": float(f.mean()) if f.size else 0.0,
        "std_flight_time_ms": float(f.std(ddof=1)) if f.size > 1 else 0.0,
        "typing_speed_cps": float(d.size / active_s) if active_s > 0 else 0.0,
        "pause_frequency": float(PAUSE_UNIT * (f > PAUSE_THRESHOLD_MS).mean()) if f.size else 0.0,
        "dwell_q10_ms": float(d_q10),
        "dwell_q50_ms": float(d_q50),
        "dwell_q90_ms": float(d_q90),
        "flight_q10_ms": float(f_q10),
        "flight_q50_ms": float(f_q50),
        "flight_q90_ms": float(f_q90),
    }


def cmu_window_features(df: pd.DataFrame) -> pd.DataFrame:
    """13D window features for every row of the CMU DSL-StrongPassword dataset."""
    hold = df[[c for c in df.columns if c.startswith("H.")]] * 1000.0
    ud = df[[c for c in df.columns if c.startswith("UD.")]] * 1000.0
    if hold.empty or ud.empty:
        raise ValueError("Dataset must contain H.* hold-time and UD.* flight-time columns")

    # The browser only records positive flights (overlapping key presses are skipped),
    # so do the same here.
    flights = ud.where(ud > 0)
    active_s = (hold.sum(axis=1) + flights.sum(axis=1)) / 1000.0

    out = pd.DataFrame(index=df.index)
    out["avg_dwell_time_ms"] = hold.mean(axis=1)
    out["std_dwell_time_ms"] = hold.std(axis=1).fillna(0.0)
    out["avg_flight_time_ms"] = flights.mean(axis=1).fillna(0.0)
    out["std_flight_time_ms"] = flights.std(axis=1).fillna(0.0)
    out["typing_speed_cps"] = hold.shape[1] / active_s.replace(0, np.nan)
    out["dwell_flight_ratio"] = out["avg_dwell_time_ms"] / (out["avg_flight_time_ms"] + 1e-5)
    n_flights = flights.notna().sum(axis=1).replace(0, np.nan)
    out["pause_frequency"] = PAUSE_UNIT * (flights > PAUSE_THRESHOLD_MS).sum(axis=1) / n_flights
    out["dwell_q10_ms"] = hold.quantile(0.10, axis=1).fillna(0.0)
    out["dwell_q50_ms"] = hold.quantile(0.50, axis=1).fillna(0.0)
    out["dwell_q90_ms"] = hold.quantile(0.90, axis=1).fillna(0.0)
    out["flight_q10_ms"] = flights.quantile(0.10, axis=1).fillna(0.0)
    out["flight_q50_ms"] = flights.quantile(0.50, axis=1).fillna(0.0)
    out["flight_q90_ms"] = flights.quantile(0.90, axis=1).fillna(0.0)
    return out.replace([np.inf, -np.inf], np.nan).fillna(0.0)


def cmu_phrase_features(df: pd.DataFrame) -> np.ndarray:
    """Raw 31D phrase timing vectors (H, DD, UD in ms) from the CMU dataset."""
    cols = [c for c in df.columns if c.startswith(("H.", "DD.", "UD."))]
    return df[cols].to_numpy(dtype=float) * 1000.0


# --------------------------------------------------------------------------- phrase
class PhraseError(ValueError):
    """Raised when a typed attempt does not match the enrollment phrase."""


def phrase_vector(events: list[dict], phrase: str = DEFAULT_PHRASE) -> np.ndarray:
    """Timing vector for one attempt at typing ``phrase``.

    ``events`` is one entry per key in typing order: ``{"key": "t", "down": ms, "up": ms}``
    with timestamps from ``performance.now()``. Returns ``[holds..., DD..., UD...]``
    (length ``3 * len(phrase) - 2``).
    """
    if len(events) != len(phrase):
        raise PhraseError(f"Expected {len(phrase)} keys, got {len(events)}")
    typed = "".join(str(e.get("key", "")) for e in events)
    if typed != phrase:
        raise PhraseError("Typed keys do not match the enrollment phrase")

    down = np.array([float(e["down"]) for e in events])
    up = np.array([float(e["up"]) for e in events])
    hold = up - down
    if np.any(hold <= 0) or np.any(hold > 2000) or np.any(np.diff(down) <= 0):
        raise PhraseError("Implausible key timings")
    dd = np.diff(down)
    ud = down[1:] - up[:-1]
    return np.concatenate([hold, dd, ud])
