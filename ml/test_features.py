"""Train/serve consistency: the dataset pipeline and live inference must build identical vectors."""
from itertools import pairwise

import numpy as np
import pandas as pd
import pytest

from ml.features import (
    PhraseError,
    cmu_window_features,
    phrase_vector,
    window_features_from_timings,
    window_vector,
)


def _cmu_row():
    # One synthetic row in the CMU column layout (seconds); one negative UD (key overlap).
    keys = ["a", "b", "c", "d"]
    row = {"subject": "s001"}
    holds = [0.09, 0.11, 0.08, 0.10]
    uds = [0.15, -0.02, 0.30]
    for k, h in zip(keys, holds):
        row[f"H.{k}"] = h
    for (k1, k2), ud, h in zip(pairwise(keys), uds, holds):
        row[f"UD.{k1}.{k2}"] = ud
        row[f"DD.{k1}.{k2}"] = ud + h
    return pd.DataFrame([row]), np.array(holds) * 1000, np.array(uds) * 1000


def test_dataset_and_live_window_features_match():
    df, holds_ms, uds_ms = _cmu_row()
    from_dataset = cmu_window_features(df).iloc[0]
    # The browser drops non-positive flights, exactly like the dataset pipeline.
    live = window_features_from_timings(holds_ms, uds_ms[uds_ms > 0])
    live_vec = window_vector(live)
    for name, value in zip(from_dataset.index, live_vec):
        assert from_dataset[name] == pytest.approx(value, rel=1e-9), name


def test_pause_frequency_is_per_ten_transitions():
    f = window_features_from_timings([100] * 5, [100, 300, 100, 300])
    assert f["pause_frequency"] == pytest.approx(5.0)


def test_phrase_vector_layout():
    events = [{"key": c, "down": i * 200.0, "up": i * 200.0 + 90.0} for i, c in enumerate("abc")]
    v = phrase_vector(events, "abc")
    assert v.tolist() == [90.0, 90.0, 90.0, 200.0, 200.0, 110.0, 110.0]


@pytest.mark.parametrize("events", [
    [{"key": "a", "down": 0, "up": 90}],
    [{"key": c, "down": i * 200.0, "up": i * 200.0 + 90.0} for i, c in enumerate("abd")],
    [{"key": c, "down": 0.0, "up": 90.0} for c in "abc"],
])
def test_phrase_vector_rejects_bad_attempts(events):
    with pytest.raises(PhraseError):
        phrase_vector(events, "abc")
