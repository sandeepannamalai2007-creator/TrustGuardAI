"""Server-side feature extraction for continuous verification.

The browser used to compute the 7 window features (average hold time, ...) and post
only those numbers. Anyone who learned a user's averages could then script requests
that always matched the profile without typing at all. Now the browser posts the raw
press/release timestamps of each key, and this module:

1. checks the timings are physically possible (a key can't be released before it is
   pressed, a window can't cover more time than has passed, nobody types 25+ keys/s);
2. rejects replays: every window must carry the one-time nonce the server issued with
   its previous answer, and keys older than the last accepted key are ignored;
3. keeps the same rolling buffer the browser used to keep (last 20 keys, last 30 s) and
   computes the features with ``ml.features.window_features_from_timings``, the
   function the benchmark uses, so training and production share one definition.

This raises the bar; it can't make a browser trustworthy. A determined attacker can
still generate realistic raw timings - see SECURITY.md.
"""
from __future__ import annotations

import secrets
import time

from ml.features import PAUSE_THRESHOLD_MS, window_features_from_timings

BUFFER_KEYS = 20          # rolling window size, as in the original browser capture
BUFFER_SECONDS = 30.0
MAX_FLIGHT_MS = 2000.0    # longer gaps are breaks, not typing rhythm
MAX_DWELL_MS = 2000.0     # a key held longer is not part of the rhythm
CLOCK_SLACK_MS = 1500.0   # network delay plus a key held across the send boundary
MAX_KEYS_PER_SECOND = 25.0


class ImplausibleTimings(ValueError):
    """The posted timings can't come from a person typing on a keyboard."""


def clock() -> float:
    """Server time in seconds. Tests replace this with a fake clock."""
    return time.time()


def issue_nonce(session: dict, now: float) -> str:
    """Give the session a fresh one-time nonce for its next window."""
    nonce = secrets.token_urlsafe(18)
    session["window_nonce"] = nonce
    session["nonce_issued_at"] = now
    return nonce


def nonce_matches(session: dict, nonce: str) -> bool:
    expected = session.get("window_nonce")
    return bool(expected) and secrets.compare_digest(expected, nonce)


def _buffer(session: dict, name: str, now: float, new_values: list[float]) -> list[float]:
    entries = [e for e in session.get(name, []) if now - e[0] <= BUFFER_SECONDS]
    entries.extend([now, v] for v in new_values)
    entries = entries[-BUFFER_KEYS:]
    session[name] = entries
    return [e[1] for e in entries]


def ingest(session: dict, keys: list[tuple[float, float]], now: float) -> dict:
    """Validate one window of ``(down_ms, up_ms)`` pairs and return its features.

    Timestamps are the browser's ``performance.now()`` values; only differences
    between them are used, never their absolute value. Updates ``session`` in place.
    Raises ``ImplausibleTimings`` if the window can't be real typing.
    """
    events = sorted(keys)
    if any(up <= down for down, up in events):
        raise ImplausibleTimings("A key was released before it was pressed.")

    watermark = session.get("last_key_down")
    if watermark is not None:
        events = [e for e in events if e[0] > watermark]

    if len(events) >= 2:
        span_ms = max(up for _, up in events) - events[0][0]
        elapsed_ms = (now - session.get("nonce_issued_at", now)) * 1000.0
        if span_ms > elapsed_ms + CLOCK_SLACK_MS:
            raise ImplausibleTimings("The keys cover more time than has passed since the last window.")
        if len(events) / max(span_ms / 1000.0, 1e-3) > MAX_KEYS_PER_SECOND:
            raise ImplausibleTimings("Faster than any person can type.")

    dwells, flights = [], []
    ups = [session["last_key_up"]] if session.get("last_key_up") is not None else []
    for down, up in events:
        dwell = round(up - down)
        if dwell <= MAX_DWELL_MS:
            dwells.append(dwell)
        earlier = [u for u in ups if u < down]
        if earlier:
            flight = round(down - max(earlier))
            if 0 < flight < MAX_FLIGHT_MS:
                flights.append(flight)
        ups.append(up)

    if events:
        session["last_key_down"] = events[-1][0]
        session["last_key_up"] = max(ups)
    session["keystroke_count"] = session.get("keystroke_count", 0) + len(events)

    dwell_buf = _buffer(session, "dwell_buffer", now, dwells)
    flight_buf = _buffer(session, "flight_buffer", now, flights)
    features = window_features_from_timings(dwell_buf, flight_buf)
    features["pause_count"] = sum(1 for f in flight_buf if f > PAUSE_THRESHOLD_MS)
    features["keystroke_count"] = session["keystroke_count"]
    features["new_keys"] = len(events)
    return features
