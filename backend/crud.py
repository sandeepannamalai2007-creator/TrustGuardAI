import json
from datetime import UTC, datetime

from db_models import (
    BehaviorProfile,
    ExamSession,
    PhraseTemplate,
    Student,
    TrustLog,
    _utcnow,
)
from sqlalchemy.orm import Session


def get_student(db: Session, student_id: str):
    return (
        db.query(Student)
        .filter(Student.student_id == student_id)
        .first()
    )


def create_student(
    db: Session,
    student_id: str,
    name: str,
    email: str
):
    existing = get_student(db, student_id)

    if existing:
        return existing

    student = Student(
        student_id=student_id,
        name=name,
        email=email
    )

    db.add(student)
    db.commit()
    db.refresh(student)

    return student


def get_behavior_profile(db: Session, student_id: int):
    return (
        db.query(BehaviorProfile)
        .filter(BehaviorProfile.student_id == student_id)
        .first()
    )


from db_models import EnrollmentBuffer

REQUIRED_ENROLLMENT_SAMPLES = 15


def get_enrollment_buffer_samples(db: Session, student_id: int):
    return db.query(EnrollmentBuffer).filter(EnrollmentBuffer.student_id == student_id).all()


def add_enrollment_sample_to_buffer(
    db: Session,
    student_id: int,
    avg_dwell_time: float,
    avg_flight_time: float,
    typing_speed: float,
    mouse_velocity: float,
    feature_vector: list[float] | None = None,
):
    buf_sample = EnrollmentBuffer(
        student_id=student_id,
        avg_dwell_time=avg_dwell_time,
        avg_flight_time=avg_flight_time,
        typing_speed=typing_speed,
        mouse_velocity=mouse_velocity,
        feature_vector=json.dumps(feature_vector) if feature_vector is not None else None,
    )
    db.add(buf_sample)
    db.commit()
    db.refresh(buf_sample)
    return buf_sample


def clear_enrollment_buffer(db: Session, student_id: int):
    db.query(EnrollmentBuffer).filter(EnrollmentBuffer.student_id == student_id).delete()
    db.commit()


def create_behavior_profile(
    db: Session,
    student_id: int,
    avg_dwell_time: float,
    avg_flight_time: float,
    typing_speed: float,
    mouse_velocity: float,
    baseline_vectors: list[list[float]] | None = None,
    sample_count: int | None = None,
):
    n = sample_count if sample_count is not None else (len(baseline_vectors) if baseline_vectors else REQUIRED_ENROLLMENT_SAMPLES)
    profile = BehaviorProfile(
        student_id=student_id,
        avg_dwell_time=avg_dwell_time,
        avg_flight_time=avg_flight_time,
        typing_speed=typing_speed,
        mouse_velocity=mouse_velocity,
        sample_count=n,
        enrollment_count=n,
        enrollment_status="BASELINE_READY",
        baseline_vectors=json.dumps(baseline_vectors) if baseline_vectors else None,
    )

    db.add(profile)
    db.commit()
    db.refresh(profile)

    return profile



DEFAULT_MAX_DRIFT_PCT = 0.10


def cap_change(current_val: float, new_val: float, max_pct: float = DEFAULT_MAX_DRIFT_PCT) -> float:
    """
    Limits the adjustment of any baseline parameter to at most max_pct (default 10%)
    of its current baseline value to prevent sudden poisoning shifts.
    """
    if current_val <= 0:
        return new_val
    max_delta = current_val * max_pct
    delta = new_val - current_val
    if abs(delta) > max_delta:
        return current_val + (max_delta if delta > 0 else -max_delta)
    return new_val


def update_behavior_profile(
    db: Session,
    profile: BehaviorProfile,
    avg_dwell_time: float,
    avg_flight_time: float,
    typing_speed: float,
    mouse_velocity: float,
):
    # Cap changes to prevent malicious parameter drift (Max 10% change per step)
    capped_dwell = cap_change(profile.avg_dwell_time, avg_dwell_time)
    capped_flight = cap_change(profile.avg_flight_time, avg_flight_time)
    capped_speed = cap_change(profile.typing_speed, typing_speed)
    capped_velocity = cap_change(profile.mouse_velocity, mouse_velocity)

    profile.avg_dwell_time = (
        profile.avg_dwell_time * profile.sample_count + capped_dwell
    ) / (profile.sample_count + 1)

    profile.avg_flight_time = (
        profile.avg_flight_time * profile.sample_count + capped_flight
    ) / (profile.sample_count + 1)

    profile.typing_speed = (
        profile.typing_speed * profile.sample_count + capped_speed
    ) / (profile.sample_count + 1)

    profile.mouse_velocity = (
        profile.mouse_velocity * profile.sample_count + capped_velocity
    ) / (profile.sample_count + 1)

    profile.sample_count += 1
    profile.enrollment_count = (profile.enrollment_count or 0) + 1

    # Transition enrollment status lifecycle: ENROLLING -> BASELINE_READY -> AUTHENTICATING
    if profile.enrollment_count >= REQUIRED_ENROLLMENT_SAMPLES:
        if profile.enrollment_status == "ENROLLING":
            profile.enrollment_status = "BASELINE_READY"
        else:
            profile.enrollment_status = "AUTHENTICATING"

    db.commit()
    db.refresh(profile)

    return profile



def create_exam_session(
    db: Session,
    student_id: int,
    session_uuid: str | None = None,
    user_agent: str | None = None,
    *,
    security_state: str = "NORMAL",
    low_windows: int = 0,
):
    session = ExamSession(
        student_id=student_id,
        session_uuid=session_uuid,
        user_agent=(user_agent or "")[:200] or None,
        last_seen_at=_utcnow(),
        security_state=security_state,
        low_windows=int(low_windows),
    )

    db.add(session)
    db.commit()
    db.refresh(session)

    return session


def latest_exam_session(db: Session, student_id: int) -> ExamSession | None:
    """Return the most recently active exam session for this student, if any."""
    return (
        db.query(ExamSession)
        .filter(ExamSession.student_id == student_id)
        .order_by(ExamSession.last_seen_at.desc(), ExamSession.id.desc())
        .first()
    )


def touch_exam_session(db: Session, exam_session_id: int | None, *, state: str | None = None,
                       trust: float | None = None, low_windows: int | None = None,
                       explanations: list[str] | None = None, ended: bool = False) -> None:
    """Keep the dashboard's view of a live session current."""
    if exam_session_id is None:
        return
    row = db.get(ExamSession, exam_session_id)
    if row is None:
        return
    row.last_seen_at = _utcnow()
    if state is not None:
        row.security_state = state
    if trust is not None:
        row.last_trust_score = float(trust)
    if low_windows is not None:
        row.low_windows = int(low_windows)
    if explanations is not None:
        row.last_explanations = json.dumps(explanations[:5])
    if ended and row.end_time is None:
        row.end_time = _utcnow()
    db.commit()


def create_trust_log(
    db: Session,
    session_id: int,
    trust_score: float,
    decision_score: float,
    avg_dwell: float,
    avg_flight: float,
    typing_speed: float,
    avg_mouse_velocity: float,
):
    log = TrustLog(
        session_id=session_id,
        trust_score=trust_score,
        decision_score=decision_score,
        avg_dwell=avg_dwell,
        avg_flight=avg_flight,
        typing_speed=typing_speed,
        avg_mouse_velocity=avg_mouse_velocity
    )

    db.add(log)
    db.commit()
    db.refresh(log)

    return log


def record_failed_login(db: Session, student: Student, max_failures: int, lock_until: datetime) -> int:
    """Count a wrong password; lock the account once max_failures is reached."""
    student.failed_logins = (student.failed_logins or 0) + 1
    if student.failed_logins >= max_failures:
        student.locked_until = lock_until
    db.commit()
    return student.failed_logins


def reset_failed_logins(db: Session, student: Student):
    if student.failed_logins or student.locked_until:
        student.failed_logins = 0
        student.locked_until = None
        db.commit()


def lock_for_review(db: Session, user_id: str, reason: str) -> None:
    """Lock the account itself, so signing in again can't escape a session lock."""
    student = get_student(db, user_id)
    if student is not None and student.review_locked_at is None:
        student.review_locked_at = _utcnow()
        student.review_lock_reason = reason[:200]
        db.commit()


def clear_review_lock(db: Session, user_id: str) -> bool:
    """Admin unlock. Returns True if the account was locked."""
    student = get_student(db, user_id)
    if student is None or student.review_locked_at is None:
        return False
    student.review_locked_at = None
    student.review_lock_reason = None
    db.commit()
    return True


def set_student_credentials(db: Session, student: Student, password_hash: str, pin_hash: str):
    student.password_hash = password_hash
    student.pin_hash = pin_hash
    db.commit()
    db.refresh(student)
    return student


def get_student_feature_history(db: Session, student_id: int):
    """
    Fetch all historical genuine trust log features for a given student
    to build the covariance matrix for the Mahalanobis distance similarity model.
    """
    return (
        db.query(TrustLog)
        .join(ExamSession, TrustLog.session_id == ExamSession.id)
        .filter(ExamSession.student_id == student_id)
        .filter(TrustLog.trust_score >= 50.0)  # Filter out bot/anomaly samples to prevent poisoning
        .all()
    )


MAX_BASELINE_VECTORS = 50


def _uniform_vectors(vectors: list[list[float]], extra: list[float] | None = None) -> list[list[float]]:
    """Keep baseline vectors rectangular; pre-13D profiles retain their existing 7D prefix."""
    combined = [list(v) for v in vectors if v]
    if extra is not None:
        combined.append(list(extra))
    if not combined:
        return []
    dim = min(len(v) for v in combined)
    return [[float(x) for x in v[:dim]] for v in combined]


def get_baseline_vectors(profile: BehaviorProfile) -> list[list[float]]:
    if not profile or not profile.baseline_vectors:
        return []
    try:
        return json.loads(profile.baseline_vectors)
    except ValueError:
        return []


def append_baseline_vector(db: Session, profile: BehaviorProfile, vector: list[float]):
    """Add a trusted window to the user's baseline, keeping the newest MAX_BASELINE_VECTORS."""
    vectors = _uniform_vectors(get_baseline_vectors(profile), extra=vector)
    profile.baseline_vectors = json.dumps(vectors[-MAX_BASELINE_VECTORS:])
    db.commit()
    db.refresh(profile)
    return profile


def get_phrase_template(db: Session, student_id: int):
    return db.query(PhraseTemplate).filter(PhraseTemplate.student_id == student_id).first()


def save_phrase_template(db: Session, student_id: int, phrase: str, template: dict, n_samples: int,
                         samples: list | None = None):
    row = get_phrase_template(db, student_id)
    if row is None:
        row = PhraseTemplate(student_id=student_id)
        db.add(row)
    row.phrase = phrase
    row.template = json.dumps(template)
    row.n_samples = n_samples
    if samples is not None:
        row.samples = json.dumps(samples)
    row.created_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()
    db.refresh(row)
    return row


def get_security_audit_logs(db: Session, limit: int = 50):
    """
    Fetch historical session trust logs joined with student records
    for the secure admin audit ledger.
    """
    return (
        db.query(TrustLog, Student.student_id)
        .join(ExamSession, TrustLog.session_id == ExamSession.id)
        .join(Student, ExamSession.student_id == Student.id)
        .order_by(TrustLog.id.desc())
        .limit(limit)
        .all()
    )
