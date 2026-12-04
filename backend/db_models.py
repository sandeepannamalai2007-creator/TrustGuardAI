from datetime import UTC, datetime

from database import Base
from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship


def _utcnow() -> datetime:
    """Naive UTC timestamp (columns are timezone-less); replaces deprecated datetime.utcnow()."""
    return datetime.now(UTC).replace(tzinfo=None)


class Student(Base):
    __tablename__ = "students"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(String, unique=True, nullable=False)
    name = Column(String, nullable=False)
    email = Column(String, unique=True)
    # scrypt hashes (backend/passwords.py). Null only for accounts created before
    # login existed; those can be claimed once via /auth/register.
    password_hash = Column(String, nullable=True)
    pin_hash = Column(String, nullable=True)
    # Per-account brute-force protection (routers/accounts.py)
    failed_logins = Column(Integer, nullable=False, default=0, server_default="0")
    locked_until = Column(DateTime, nullable=True)
    # Set when a monitored session is LOCKED; blocks sign-in until an admin reviews it.
    review_locked_at = Column(DateTime, nullable=True)
    review_lock_reason = Column(String, nullable=True)

    profiles = relationship("BehaviorProfile", back_populates="student")
    sessions = relationship("ExamSession", back_populates="student")


class BehaviorProfile(Base):
    __tablename__ = "behavior_profiles"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"))
    avg_dwell_time = Column(Float)
    avg_flight_time = Column(Float)
    typing_speed = Column(Float)
    mouse_velocity = Column(Float)
    sample_count = Column(Integer, default=0)
    enrollment_status = Column(String, default="ENROLLING")
    enrollment_count = Column(Integer, default=0)
    # JSON list of 7D window vectors (ml/features.WINDOW_FEATURES): the enrollment
    # windows plus later windows that passed the poisoning shield (capped, FIFO).
    # The per-user verifier template is built from these.
    baseline_vectors = Column(Text, nullable=True)

    student = relationship("Student", back_populates="profiles")



class EnrollmentBuffer(Base):
    __tablename__ = "enrollment_buffers"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"), nullable=False)
    avg_dwell_time = Column(Float, nullable=False)
    avg_flight_time = Column(Float, nullable=False)
    typing_speed = Column(Float, nullable=False)
    mouse_velocity = Column(Float, nullable=False)
    feature_vector = Column(Text, nullable=True)  # JSON 7D window vector
    created_at = Column(DateTime, default=_utcnow)


class PhraseTemplate(Base):
    """Per-user keystroke template for the fixed enrollment phrase (ml/verifier.py)."""
    __tablename__ = "phrase_templates"

    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"), unique=True, nullable=False)
    phrase = Column(String, nullable=False)
    template = Column(Text, nullable=False)  # JSON verifier.Template
    n_samples = Column(Integer, nullable=False)
    # JSON list of the phrase timing vectors behind the template, so accepted
    # step-up attempts can be added and the template refitted.
    samples = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utcnow)


class ExamSession(Base):
    __tablename__ = "exam_sessions"


    id = Column(Integer, primary_key=True, index=True)
    student_id = Column(Integer, ForeignKey("students.id"))
    start_time = Column(DateTime, default=_utcnow)
    end_time = Column(DateTime)
    # Live summary for the proctor dashboard (updated on every window; see crud.touch_exam_session)
    session_uuid = Column(String(64), unique=True, index=True, nullable=True)
    user_agent = Column(String(200), nullable=True)
    security_state = Column(String(16), nullable=False, default="NORMAL", server_default="NORMAL")
    last_trust_score = Column(Float, nullable=True)
    low_windows = Column(Integer, nullable=False, default=0, server_default="0")
    last_seen_at = Column(DateTime, nullable=True)
    last_explanations = Column(Text, nullable=True)

    student = relationship("Student", back_populates="sessions")
    trust_logs = relationship("TrustLog", back_populates="session")


class TrustLog(Base):
    __tablename__ = "trust_logs"

    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(Integer, ForeignKey("exam_sessions.id"))
    timestamp = Column(DateTime, default=_utcnow)
    trust_score = Column(Float)
    decision_score = Column(Float)
    avg_dwell = Column(Float)
    avg_flight = Column(Float)
    typing_speed = Column(Float)
    avg_mouse_velocity = Column(Float)

    session = relationship("ExamSession", back_populates="trust_logs")


class SecurityPolicy(Base):
    """Single row (id=1): the admin-editable security policy as JSON (backend/policy.py)."""
    __tablename__ = "security_policy"

    id = Column(Integer, primary_key=True)
    values_json = Column(Text, nullable=False)
    updated_at = Column(DateTime, nullable=True)
    updated_by = Column(String(64), nullable=True)


class AuditLog(Base):
    """
    Cryptographically verifiable tamper-evident security audit log with SHA-256 hash chaining.
    """
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    timestamp = Column(DateTime, default=_utcnow, nullable=False)
    actor = Column(String, nullable=False)
    action = Column(String, nullable=False)
    target = Column(String, nullable=False)
    result = Column(String, nullable=False)
    details = Column(String, nullable=True)
    ip_address = Column(String, nullable=True)
    previous_hash = Column(String(64), nullable=False)
    event_hash = Column(String(64), nullable=False)
