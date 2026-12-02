import logging

import pandas as pd

try:
    from ml.features import cmu_window_features
except ImportError:  # executed from inside ml/
    from features import cmu_window_features

logger = logging.getLogger(__name__)


def load_dataset(path):
    """Load the CMU Keystroke Dynamics dataset."""
    df = pd.read_csv(path)
    logger.info("Dataset loaded: %s rows, %s columns", df.shape[0], df.shape[1])
    return df


def engineer_features(df):
    """7D window features, defined once in ml/features.py and shared with inference."""
    return cmu_window_features(df)
