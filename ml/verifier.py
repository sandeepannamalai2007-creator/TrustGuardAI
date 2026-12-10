"""Per-user keystroke verifier (scaled Manhattan distance).

Why this model
--------------
Keystroke dynamics is a *verification* problem: "is this the enrolled user?".
A single anomaly detector trained on everyone's typing only learns what normal
human typing looks like - and an impostor is also a normal human. On the CMU
benchmark that global approach scores close to chance (see docs/ML_EVALUATION.md),
while a small model per user is several times more accurate.

Scaled Manhattan (Killourhy & Maxion, 2009) was chosen because it is among the
best detectors on that benchmark, needs no training loop, stays stable with only
a handful of enrollment samples (unlike a covariance matrix), and every part of
the score can be explained feature by feature.

Score calibration
-----------------
A raw distance means nothing to a user, so each template stores ``d_ref``: the
median of its own leave-one-out enrollment distances (how far a typical genuine
sample lands), multiplied by a ``margin``. Similarity is
``100 * 0.5 ** (d / d_ref)``, so a sample exactly as far as ``d_ref`` scores 50 -
the default accept/reject threshold.

The quantile and margins were tuned on CMU subjects 1-25 and the resulting
error rates are reported on subjects 26-51 (ml/benchmark.py):

* ``PHRASE_MARGIN`` - roughly balanced false accepts / false rejects for the
  strong, active check (enrollment phrase, step-up).
* ``WINDOW_MARGIN`` - the passive free-text window signal is weak, so it is
  deliberately lenient: it only flags large deviations, and the state machine then
  asks for the phrase check instead of locking the user out on a noisy reading.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np

MIN_ENROLLMENT_SAMPLES = 5
DEFAULT_QUANTILE = 0.5
PHRASE_MARGIN = 1.85
WINDOW_MARGIN = 2.9
# Median per-feature MAD across CMU tuning subjects 1-25 for the 13D window vector.
# Shrinking small-n per-user scales toward this prior prevents early baselines from
# collapsing d_ref and over-challenging genuine students while fading out as n -> 50.
WINDOW_PRIOR_SCALE = (
    4.7801, 3.434, 40.2639, 51.1204, 0.6284, 0.1279, 0.9362,
    5.555, 5.5287, 7.8691, 13.6595, 27.5498, 94.1691,
)
WINDOW_PRIOR_WEIGHT = 10.0
# Spread floors stop a feature that happened to be nearly constant during
# enrollment from dominating the distance.
RELATIVE_SCALE_FLOOR = 0.05
ABSOLUTE_SCALE_FLOOR = 1e-3


@dataclass
class Template:
    mean: list[float]
    scale: list[float]
    d_ref: float
    n_samples: int

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Template:
        return cls(
            mean=[float(v) for v in d["mean"]],
            scale=[float(v) for v in d["scale"]],
            d_ref=float(d["d_ref"]),
            n_samples=int(d["n_samples"]),
        )


def _center_scale(
    X: np.ndarray,
    prior_arr: np.ndarray | None = None,
    prior_weight: float = 0.0,
) -> tuple[np.ndarray, np.ndarray]:
    mean = X.mean(axis=0)
    mad = np.abs(X - mean).mean(axis=0)
    floor = np.maximum(RELATIVE_SCALE_FLOOR * np.abs(mean), ABSOLUTE_SCALE_FLOOR)
    scale = np.maximum(mad, floor)
    if prior_arr is not None and prior_weight > 0.0:
        w = len(X) / (len(X) + prior_weight)
        scale = w * scale + (1.0 - w) * prior_arr
    return mean, scale


def _distance(mean: np.ndarray, scale: np.ndarray, X: np.ndarray) -> np.ndarray:
    """Mean scaled absolute deviation (per feature, so it is dimension-independent)."""
    return (np.abs(np.atleast_2d(X) - mean) / scale).mean(axis=1)


def fit(
    samples,
    quantile: float = DEFAULT_QUANTILE,
    margin: float = 1.0,
    prior_scale=None,
    prior_weight: float = 0.0,
) -> Template:
    """Build a template from enrollment samples (n_samples x n_features)."""
    X = np.asarray(samples, dtype=float)
    if X.ndim != 2 or len(X) < MIN_ENROLLMENT_SAMPLES:
        raise ValueError(f"Need at least {MIN_ENROLLMENT_SAMPLES} enrollment samples")
    if not np.all(np.isfinite(X)):
        raise ValueError("Enrollment samples contain non-finite values")

    prior_arr = None
    if prior_scale is not None and prior_weight > 0.0:
        prior_arr = np.asarray(prior_scale[: X.shape[1]], dtype=float)
        if len(prior_arr) != X.shape[1]:
            raise ValueError("prior_scale dimension must match sample dimension")

    mean, scale = _center_scale(X, prior_arr=prior_arr, prior_weight=prior_weight)
    # Leave-one-out: how far does each genuine sample fall from a template built without it?
    loo = np.empty(len(X))
    for i in range(len(X)):
        rest = np.delete(X, i, axis=0)
        m, s = _center_scale(rest, prior_arr=prior_arr, prior_weight=prior_weight)
        loo[i] = _distance(m, s, X[i])[0]
    d_ref = float(max(np.quantile(loo, quantile) * margin, 1e-6))
    return Template(mean.tolist(), scale.tolist(), d_ref, len(X))


def distance(template: Template, x) -> float:
    return float(_distance(np.asarray(template.mean), np.asarray(template.scale), np.asarray(x, dtype=float))[0])


def similarity(template: Template, x) -> float:
    """0-100 similarity; 50 is the accept/reject boundary (distance == d_ref)."""
    return float(100.0 * 0.5 ** (distance(template, x) / template.d_ref))


def similarity_many(template: Template, X) -> np.ndarray:
    d = _distance(np.asarray(template.mean), np.asarray(template.scale), np.asarray(X, dtype=float))
    return 100.0 * 0.5 ** (d / template.d_ref)


def explain(template: Template, x, names: list[str], top: int = 3) -> list[str]:
    """Human-readable list of the features that deviate most from the template."""
    x = np.asarray(x, dtype=float)
    z = np.abs(x - np.asarray(template.mean)) / np.asarray(template.scale)
    order = np.argsort(z)[::-1][:top]
    return [
        f"{names[i]}: {x[i]:.1f} vs baseline {template.mean[i]:.1f} ({z[i]:.1f}x typical variation)"
        for i in order
    ]
