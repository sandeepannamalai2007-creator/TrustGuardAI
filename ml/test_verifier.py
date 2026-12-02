import numpy as np
import pytest

from ml import verifier


def _user(rng, center, n):
    return center + rng.normal(0, 0.05 * np.abs(center), size=(n, len(center)))


def test_fit_requires_minimum_samples():
    with pytest.raises(ValueError):
        verifier.fit(np.ones((verifier.MIN_ENROLLMENT_SAMPLES - 1, 3)))


def test_genuine_scores_above_impostor():
    rng = np.random.default_rng(1)
    a, b = np.array([100.0, 150.0, 80.0, 200.0]), np.array([140.0, 90.0, 120.0, 260.0])
    t = verifier.fit(_user(rng, a, 20), margin=verifier.PHRASE_MARGIN)
    genuine = verifier.similarity_many(t, _user(rng, a, 50))
    impostor = verifier.similarity_many(t, _user(rng, b, 50))
    assert np.mean(genuine >= 50) > 0.8
    assert np.mean(impostor >= 50) < 0.05


def test_similarity_is_bounded_and_monotonic():
    rng = np.random.default_rng(2)
    t = verifier.fit(_user(rng, np.array([100.0, 100.0]), 10))
    near = verifier.similarity(t, t.mean)
    far = verifier.similarity(t, [400.0, 400.0])
    assert near == pytest.approx(100.0)
    assert 0.0 <= far < near


def test_template_round_trip():
    rng = np.random.default_rng(3)
    t = verifier.fit(_user(rng, np.array([10.0, 20.0, 30.0]), 8))
    t2 = verifier.Template.from_dict(t.to_dict())
    x = [11.0, 19.0, 31.0]
    assert verifier.similarity(t, x) == verifier.similarity(t2, x)


def test_constant_feature_does_not_dominate():
    X = np.column_stack([np.full(10, 50.0), np.linspace(90, 110, 10)])
    t = verifier.fit(X)
    # a 2% change in the feature that never varied must not collapse the score
    assert verifier.similarity(t, [51.0, 100.0]) > 50.0
