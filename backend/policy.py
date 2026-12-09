"""Security policy: the rules for challenging, locking and forgetting, editable by an admin.

One row in ``security_policy`` (migration 007) holds the values as JSON; anything not
stored falls back to the defaults below, which are the values the system shipped
with. Read once per request with ``get_policy(db)``; change with
``PUT /admin/policy`` (admin token + admin PIN, audit-logged).
"""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields

from db_models import SecurityPolicy, _utcnow
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Policy:
    # Continuous verification
    accept_threshold: float = 50.0       # a window scoring below this counts as low trust
    adaptive_threshold: bool = False     # off by default; shifts threshold +/-15 per student by stability
    escalation_windows: int = 3          # low windows in a row to move up one state
    deescalation_windows: int = 2        # good windows in a row to move down one state
    max_step_up_failures: int = 5        # failed step-ups before the session locks
    # Accounts
    max_failed_logins: int = 5
    login_lockout_minutes: int = 15
    session_timeout_minutes: int = 60    # lifetime of tokens issued at sign-in
    # Data retention
    enrollment_retention_days: int = int(os.environ.get("RETENTION_ENROLLMENT_DAYS", "30"))
    trust_log_retention_days: int = int(os.environ.get("RETENTION_TRUST_LOGS_DAYS", "90"))


# Inclusive limits; PolicyUpdateRequest enforces the same ranges at the API edge.
LIMITS = {
    "accept_threshold": (20, 90),
    "escalation_windows": (1, 10),
    "deescalation_windows": (1, 10),
    "max_step_up_failures": (1, 10),
    "max_failed_logins": (3, 20),
    "login_lockout_minutes": (1, 1440),
    "session_timeout_minutes": (10, 720),
    "enrollment_retention_days": (1, 365),
    "trust_log_retention_days": (7, 730),
}
NAMES = {f.name for f in fields(Policy)}


def _row(db: Session) -> SecurityPolicy | None:
    return db.get(SecurityPolicy, 1)


def get_policy(db: Session) -> Policy:
    row = _row(db)
    stored = json.loads(row.values_json) if row and row.values_json else {}
    return Policy(**{k: v for k, v in stored.items() if k in NAMES})


def policy_meta(db: Session) -> tuple[str | None, object]:
    row = _row(db)
    return (row.updated_by, row.updated_at) if row else (None, None)


def update_policy(db: Session, changes: dict, actor: str) -> tuple[Policy, dict]:
    """Apply validated changes. Returns the new policy and {name: (old, new)} for the audit log."""
    unknown = set(changes) - NAMES
    if unknown:
        raise ValueError(f"Unknown policy settings: {', '.join(sorted(unknown))}")
    for name, value in changes.items():
        if name in LIMITS:
            lo, hi = LIMITS[name]
            if not lo <= value <= hi:
                raise ValueError(f"{name} must be between {lo} and {hi}")

    current = get_policy(db)
    new = Policy(**{**asdict(current), **changes})
    diff = {k: (getattr(current, k), getattr(new, k)) for k in changes if getattr(current, k) != getattr(new, k)}
    if diff:
        row = _row(db) or SecurityPolicy(id=1)
        row.values_json = json.dumps(asdict(new))
        row.updated_at = _utcnow()
        row.updated_by = actor
        db.add(row)
        db.commit()
    return new, diff
