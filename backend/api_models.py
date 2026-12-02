from pydantic import BaseModel, Field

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
    admin_pin: str | None = None


class StartSessionResponse(BaseModel):
    session_id: str
    status: str
    message: str
    access_token: str | None = None
    token_type: str = "bearer"


class AdminLoginRequest(BaseModel):
    admin_pin: str = Field(..., min_length=1, max_length=50)




# ==========================
# Feature Models
# ==========================

class FeatureRequest(BaseModel):
    session_id: str

    avg_dwell_time_ms: float = Field(..., ge=0)
    std_dwell_time_ms: float = Field(..., ge=0)

    avg_flight_time_ms: float = Field(..., ge=0)
    std_flight_time_ms: float = Field(..., ge=0)

    typing_speed_cps: float = Field(..., ge=0)

    avg_mouse_velocity_px_s: float = Field(..., ge=0)

    click_count: int = Field(..., ge=0)
    keystroke_count: int = Field(default=0, ge=0)
    pause_count: int = Field(default=0, ge=0)
    # Pauses (key-up -> key-down gap > 200 ms) per 10 key transitions; same
    # definition as training (ml/features.py).
    pause_frequency: float = Field(default=0.0, ge=0, le=10)

    session_duration_s: float = Field(..., ge=0)



class FeatureResponse(BaseModel):
    status: str
    message: str
    trust_score: float
    security_state: str = "NORMAL"
    step_up_required: bool = False
    adaptive_threshold: float = 50.0
    explanations: list[str] = []
    plausibility_score: float | None = None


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
    """Step-up with either the typing-signature phrase (preferred) or the PIN."""
    session_id: str
    pin: str | None = Field(default=None, min_length=1, max_length=10, description="The user's personal step-up PIN")
    phrase_attempt: list[KeyEvent] | None = None


class OverrideLockRequest(BaseModel):
    session_id: str
    admin_pin: str = Field(..., min_length=1, max_length=10)


class OverrideUnlockRequest(BaseModel):
    session_id: str
    admin_pin: str = Field(..., min_length=1, max_length=10)
