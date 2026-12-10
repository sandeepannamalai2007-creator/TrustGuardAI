from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# ==========================
# Student Models
# ==========================

class StudentCreate(BaseModel):
    student_id: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=100)


class StudentResponse(BaseModel):
    student_id: str
    name: str
    email: str
    message: str


# ==========================
# Session Models
# ==========================

USER_ID_PATTERN = r"^[A-Za-z0-9._-]{2,50}$"


class RegisterRequest(BaseModel):
    user_id: str = Field(..., pattern=USER_ID_PATTERN, description="2-50 letters, digits, '.', '_' or '-'")
    password: str = Field(..., min_length=8, max_length=128)
    step_up_pin: str = Field(..., pattern=r"^\d{4,8}$", description="Personal 4-8 digit PIN for step-up checks")


class RegisterResponse(BaseModel):
    status: str
    user_id: str


class StartSessionRequest(BaseModel):
    """Sign in and start a monitored session."""
    user_id: str = Field(..., min_length=2, max_length=50)
    password: str = Field(..., min_length=1, max_length=128)
    demo_mode: bool = True


class StartSessionResponse(BaseModel):
    session_id: str
    status: str
    message: str
    access_token: str | None = None
    token_type: str = "bearer"
    window_nonce: str | None = None
    security_state: str = "NORMAL"
    step_up_required: bool = False


class AdminLoginRequest(BaseModel):
    admin_pin: str = Field(..., min_length=1, max_length=50)




# ==========================
# Feature Models
# ==========================

class KeyTiming(BaseModel):
    """One key press in a monitoring window: performance.now() timestamps in ms.

    No key identity is sent, only timing.
    """
    model_config = ConfigDict(extra="forbid")
    down: float = Field(..., ge=0, le=1e9)
    up: float = Field(..., ge=0, le=1e9)


class TimingWindowRequest(BaseModel):
    """Raw key timings since the previous window. The server computes the features.

    ``extra="forbid"`` rejects the old payload (client-computed averages) outright.
    """
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(..., max_length=64)
    nonce: str = Field(..., min_length=16, max_length=64)
    keys: list[KeyTiming] = Field(default_factory=list, max_length=200)
    # Context only: recorded with the trust log, never used in scoring.
    avg_mouse_velocity_px_s: float = Field(default=0.0, ge=0, le=100000)
    click_count: int = Field(default=0, ge=0, le=100000)


class FeatureResponse(BaseModel):
    status: str
    message: str
    trust_score: float
    security_state: str = "NORMAL"
    step_up_required: bool = False
    adaptive_threshold: float = 50.0
    explanations: list[str] = []
    plausibility_score: float | None = None
    next_nonce: str | None = None


# ==========================
# Admin override request models
# ==========================

class KeyEvent(BaseModel):
    """One key press while typing the enrollment phrase (performance.now() ms)."""
    key: str = Field(..., min_length=1, max_length=1)
    down: float = Field(..., ge=0)
    up: float = Field(..., ge=0)


class PhraseEnrollRequest(BaseModel):
    session_id: str
    attempts: list[list[KeyEvent]] = Field(..., min_length=1, max_length=60)
    replace: bool = False


class PhraseEnrollResponse(BaseModel):
    status: str
    phrase: str
    n_samples: int
    rejected_attempts: int


class PhraseStatusResponse(BaseModel):
    enrolled: bool
    phrase: str
    n_samples: int = 0
    min_attempts: int


class StepUpVerifyRequest(BaseModel):
    """Step-up with either the typing-signature phrase (2 attempts) or the personal PIN."""
    session_id: str
    pin: str | None = Field(default=None, min_length=1, max_length=10, description="The user's personal step-up PIN")
    phrase_attempt: list[KeyEvent] | None = None
    phrase_attempts: list[list[KeyEvent]] | None = Field(default=None, min_length=1, max_length=5)


class OverrideLockRequest(BaseModel):
    session_id: str
    admin_pin: str = Field(..., min_length=1, max_length=10)


class SessionEndRequest(BaseModel):
    session_id: str = Field(..., max_length=64)


# ---------------------------------------------------------------- proctor dashboard (read-only)
class DashboardEvent(BaseModel):
    id: int
    timestamp: datetime
    actor: str
    action: str
    target: str
    result: str
    details: str | None = None
    event_hash: str | None = None


class SessionSummary(BaseModel):
    session_id: str | None
    user_id: str
    name: str
    started_at: datetime | None
    last_seen_at: datetime | None
    ended_at: datetime | None
    active: bool
    duration_s: float
    device: str | None
    security_state: str
    enrolling: bool
    trust_score: float | None
    low_windows: int
    explanations: list[str]


class TrustPoint(BaseModel):
    timestamp: datetime
    trust_score: float


class SessionDetail(SessionSummary):
    trust_history: list[TrustPoint]
    events: list[DashboardEvent]
    account_locked: bool
    account_lock_reason: str | None


class TrendBucket(BaseModel):
    start: datetime
    average: float | None
    lowest: float | None
    windows: int


class OverviewResponse(BaseModel):
    generated_at: datetime
    window_minutes: int
    active_sessions: int
    states: dict[str, int]
    enrolling: int
    needs_review: int
    locked_accounts: int
    average_trust: float | None
    accept_threshold: float
    step_ups_passed: int
    step_ups_failed: int
    trust_trend: list[TrendBucket]
    recent_events: list[DashboardEvent]
    audit_entries: int
    session_store: str


class FeatureBaseline(BaseModel):
    mean: float
    spread: float  # standard deviation across the enrolled windows


class BehaviorWindow(BaseModel):
    timestamp: datetime
    trust_score: float | None
    avg_dwell_time_ms: float | None
    avg_flight_time_ms: float | None
    typing_speed_cps: float | None
    mouse_velocity_px_s: float | None


class BehaviorResponse(BaseModel):
    session_id: str
    user_id: str
    name: str
    enrollment_status: str
    baseline_windows: int
    # Only the features stored per window (trust_logs) are compared here.
    baseline: dict[str, FeatureBaseline]
    windows: list[BehaviorWindow]


class Threat(BaseModel):
    session: SessionSummary
    severity: str
    detected_at: datetime | None
    reasons: list[str]


class AuditPage(BaseModel):
    items: list[DashboardEvent]
    next_before_id: int | None


class StudentSummary(BaseModel):
    user_id: str
    name: str
    has_password: bool
    enrollment_status: str
    baseline_windows: int
    signature_samples: int
    account_locked: bool
    account_lock_reason: str | None
    last_session_at: datetime | None


class PolicyValues(BaseModel):
    accept_threshold: float
    adaptive_threshold: bool
    escalation_windows: int
    deescalation_windows: int
    max_step_up_failures: int
    max_failed_logins: int
    login_lockout_minutes: int
    session_timeout_minutes: int
    enrollment_retention_days: int
    trust_log_retention_days: int


class PolicyResponse(PolicyValues):
    updated_by: str | None = None
    updated_at: datetime | None = None
    limits: dict[str, tuple[float, float]]


class PolicyUpdateRequest(BaseModel):
    """Only the settings to change, plus the admin PIN. Unknown settings are rejected."""
    model_config = ConfigDict(extra="forbid")
    admin_pin: str = Field(..., min_length=1, max_length=10)
    accept_threshold: float | None = Field(None, ge=20, le=90)
    adaptive_threshold: bool | None = None
    escalation_windows: int | None = Field(None, ge=1, le=10)
    deescalation_windows: int | None = Field(None, ge=1, le=10)
    max_step_up_failures: int | None = Field(None, ge=1, le=10)
    max_failed_logins: int | None = Field(None, ge=3, le=20)
    login_lockout_minutes: int | None = Field(None, ge=1, le=1440)
    session_timeout_minutes: int | None = Field(None, ge=10, le=720)
    enrollment_retention_days: int | None = Field(None, ge=1, le=365)
    trust_log_retention_days: int | None = Field(None, ge=7, le=730)


class AccountUnlockRequest(BaseModel):
    user_id: str = Field(..., min_length=1, max_length=64)
    admin_pin: str = Field(..., min_length=1, max_length=10)


class OverrideUnlockRequest(BaseModel):
    session_id: str
    admin_pin: str = Field(..., min_length=1, max_length=10)
