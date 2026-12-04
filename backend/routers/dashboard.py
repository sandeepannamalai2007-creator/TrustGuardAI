"""Read-only proctor dashboard API: overview, sessions, threats, audit log, students.

Every endpoint needs an admin bearer token (POST /admin/login). Nothing here changes
state; locking and unlocking stay in routers/admin.py, which also require the admin PIN.

Live session state is read from the exam_sessions table, which monitoring keeps current
on every window (crud.touch_exam_session), not from the short-lived session store.
"""
import json
import re
from dataclasses import asdict
from datetime import UTC, datetime, timedelta

import policy
import session_manager
from api_models import (
    AuditPage,
    BehaviorResponse,
    BehaviorWindow,
    DashboardEvent,
    FeatureBaseline,
    OverviewResponse,
    PolicyResponse,
    SessionDetail,
    SessionSummary,
    StudentSummary,
    Threat,
    TrendBucket,
    TrustPoint,
)
from auth import verify_admin_token
from database import get_db
from db_models import (
    AuditLog,
    BehaviorProfile,
    EnrollmentBuffer,
    ExamSession,
    PhraseTemplate,
    Student,
    TrustLog,
)
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from ml.features import WINDOW_FEATURES

router = APIRouter(prefix="/admin", tags=["dashboard"], dependencies=[Depends(verify_admin_token)])

ACTIVE_WINDOW = timedelta(minutes=2)       # no window for 2 min = no longer active
STATES = ("NORMAL", "SUSPICIOUS", "HIGH_RISK", "LOCKED")
SEVERITY = {"SUSPICIOUS": "medium", "HIGH_RISK": "high", "LOCKED": "critical"}
TREND_BUCKETS = 12
MAX_TREND_ROWS = 50_000


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # DB stores naive UTC


def describe_device(user_agent: str | None) -> str | None:
    """'Chrome, Windows' from a user-agent string; None if unknown."""
    if not user_agent:
        return None
    ua = user_agent
    browser = next((name for pattern, name in (
        (r"Edg/", "Edge"), (r"OPR/", "Opera"), (r"Firefox/", "Firefox"),
        (r"Chrome/|CriOS/", "Chrome"), (r"Safari/", "Safari"),
    ) if re.search(pattern, ua)), None)
    os_name = next((name for pattern, name in (
        (r"Windows", "Windows"), (r"iPhone|iPad", "iOS"), (r"Mac OS X", "macOS"),
        (r"Android", "Android"), (r"CrOS", "ChromeOS"), (r"Linux", "Linux"),
    ) if re.search(pattern, ua)), None)
    parts = [p for p in (browser, os_name) if p]
    return ", ".join(parts) if parts else ua[:40]


def _event(log: AuditLog) -> DashboardEvent:
    return DashboardEvent(id=log.id, timestamp=log.timestamp, actor=log.actor, action=log.action,
                          target=log.target, result=log.result, details=log.details, event_hash=log.event_hash)


def _enrolling_ids(db: Session, student_ids: set[int]) -> set[int]:
    if not student_ids:
        return set()
    done = {sid for (sid,) in db.query(BehaviorProfile.student_id).filter(
        BehaviorProfile.student_id.in_(student_ids), BehaviorProfile.enrollment_status != "ENROLLING")}
    return student_ids - done


def _summaries(db: Session, rows: list[ExamSession]) -> list[SessionSummary]:
    now = _now()
    students = {s.id: s for s in db.query(Student).filter(Student.id.in_({r.student_id for r in rows}))} if rows else {}
    enrolling = _enrolling_ids(db, {r.student_id for r in rows})
    out = []
    for r in rows:
        student = students.get(r.student_id)
        active = r.end_time is None and r.last_seen_at is not None and now - r.last_seen_at <= ACTIVE_WINDOW
        end = r.end_time or r.last_seen_at or r.start_time
        out.append(SessionSummary(
            session_id=r.session_uuid,
            user_id=student.student_id if student else "unknown",
            name=student.name if student else "unknown",
            started_at=r.start_time,
            last_seen_at=r.last_seen_at,
            ended_at=r.end_time,
            active=active,
            duration_s=max(0.0, (end - r.start_time).total_seconds()) if end and r.start_time else 0.0,
            device=describe_device(r.user_agent),
            security_state=r.security_state or "NORMAL",
            enrolling=r.student_id in enrolling,
            trust_score=r.last_trust_score,
            low_windows=r.low_windows or 0,
            explanations=json.loads(r.last_explanations) if r.last_explanations else [],
        ))
    return out


def _active_query(db: Session):
    return db.query(ExamSession).filter(ExamSession.end_time.is_(None),
                                        ExamSession.last_seen_at >= _now() - ACTIVE_WINDOW)


@router.get("/overview", response_model=OverviewResponse)
def overview(
    window_minutes: int = Query(60, description="Trend and step-up window: 60, 1440 (24 h) or 10080 (7 days)"),
    db: Session = Depends(get_db),
):
    if window_minutes not in (60, 1440, 10080):
        raise HTTPException(status_code=422, detail="window_minutes must be 60, 1440 or 10080")
    now = _now()
    since = now - timedelta(minutes=window_minutes)

    active = _summaries(db, _active_query(db).all())
    states = {s: 0 for s in STATES}
    for s in active:
        states[s.security_state] = states.get(s.security_state, 0) + 1

    logs = (db.query(TrustLog.timestamp, TrustLog.trust_score).filter(TrustLog.timestamp >= since)
            .order_by(TrustLog.timestamp.desc()).limit(MAX_TREND_ROWS).all())
    step = timedelta(minutes=window_minutes) / TREND_BUCKETS
    buckets = [[] for _ in range(TREND_BUCKETS)]
    for ts, score in logs:
        if score is not None:
            buckets[min(TREND_BUCKETS - 1, int((ts - since) / step))].append(score)
    trend = [TrendBucket(start=since + i * step,
                         average=round(sum(b) / len(b), 1) if b else None,
                         lowest=round(min(b), 1) if b else None, windows=len(b))
             for i, b in enumerate(buckets)]
    scores = [score for _, score in logs if score is not None]

    def count(action: str) -> int:
        return db.query(func.count(AuditLog.id)).filter(AuditLog.action == action, AuditLog.timestamp >= since).scalar()

    return OverviewResponse(
        generated_at=now,
        window_minutes=window_minutes,
        active_sessions=len(active),
        states=states,
        enrolling=sum(1 for s in active if s.enrolling),
        needs_review=sum(1 for s in active if s.security_state != "NORMAL"),
        locked_accounts=db.query(func.count(Student.id)).filter(Student.review_locked_at.isnot(None)).scalar(),
        average_trust=round(sum(scores) / len(scores), 1) if scores else None,
        accept_threshold=float(policy.get_policy(db).accept_threshold),
        step_ups_passed=count("step_up_success"),
        step_ups_failed=count("step_up_failure"),
        trust_trend=trend,
        recent_events=[_event(e) for e in db.query(AuditLog).order_by(AuditLog.id.desc()).limit(8)],
        audit_entries=db.query(func.count(AuditLog.id)).scalar(),
        session_store="redis" if session_manager.redis_client is not None else "sqlite",
    )


@router.get("/sessions", response_model=list[SessionSummary])
def list_sessions(
    state: str | None = Query(None, description="NORMAL, SUSPICIOUS, HIGH_RISK or LOCKED"),
    q: str | None = Query(None, max_length=64, description="Search user ID or name"),
    active_only: bool = True,
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = _active_query(db) if active_only else db.query(ExamSession)
    if state:
        if state not in STATES:
            raise HTTPException(status_code=422, detail=f"state must be one of {', '.join(STATES)}")
        query = query.filter(ExamSession.security_state == state)
    if q:
        like = f"%{q}%"
        query = query.join(Student, Student.id == ExamSession.student_id).filter(
            or_(Student.student_id.ilike(like), Student.name.ilike(like), ExamSession.session_uuid.ilike(like)))
    rows = query.order_by(ExamSession.last_seen_at.desc()).limit(limit).all()
    return _summaries(db, rows)


@router.get("/sessions/{session_id}", response_model=SessionDetail)
def session_detail(session_id: str, db: Session = Depends(get_db)):
    row = db.query(ExamSession).filter(ExamSession.session_uuid == session_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Session not found")
    summary = _summaries(db, [row])[0]
    history = (db.query(TrustLog).filter(TrustLog.session_id == row.id)
               .order_by(TrustLog.timestamp.desc()).limit(500).all())
    events = (db.query(AuditLog).filter(AuditLog.target == session_id)
              .order_by(AuditLog.id.desc()).limit(50).all())
    student = db.get(Student, row.student_id)
    return SessionDetail(
        **summary.model_dump(),
        trust_history=[TrustPoint(timestamp=t.timestamp, trust_score=t.trust_score)
                       for t in reversed(history) if t.trust_score is not None],
        events=[_event(e) for e in events],
        account_locked=bool(student and student.review_locked_at),
        account_lock_reason=student.review_lock_reason if student else None,
    )


# Features stored per window in trust_logs, and their index in the 7D baseline vectors.
_STORED = {"avg_dwell_time_ms": "avg_dwell", "avg_flight_time_ms": "avg_flight", "typing_speed_cps": "typing_speed"}


@router.get("/sessions/{session_id}/behavior", response_model=BehaviorResponse)
def session_behavior(session_id: str, db: Session = Depends(get_db)):
    """One session's per-window typing features next to the student's enrolled baseline.

    Raw key timings are never stored, so this covers the three features kept per window
    (hold time, gap, speed) plus mouse speed, which is context only and never scored.
    """
    row = db.query(ExamSession).filter(ExamSession.session_uuid == session_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Session not found")
    student = db.get(Student, row.student_id)
    profile = db.query(BehaviorProfile).filter(BehaviorProfile.student_id == row.student_id).first()
    complete = profile is not None and profile.enrollment_status != "ENROLLING"
    vectors = json.loads(profile.baseline_vectors) if complete and profile.baseline_vectors else []

    baseline = {}
    for name in _STORED:
        values = [v[WINDOW_FEATURES.index(name)] for v in vectors if len(v) == len(WINDOW_FEATURES)]
        if values:
            mean = sum(values) / len(values)
            spread = (sum((x - mean) ** 2 for x in values) / max(len(values) - 1, 1)) ** 0.5
            baseline[name] = FeatureBaseline(mean=round(mean, 2), spread=round(spread, 2))

    logs = (db.query(TrustLog).filter(TrustLog.session_id == row.id)
            .order_by(TrustLog.timestamp.desc()).limit(500).all())
    windows = [BehaviorWindow(timestamp=t.timestamp, trust_score=t.trust_score, avg_dwell_time_ms=t.avg_dwell,
                              avg_flight_time_ms=t.avg_flight, typing_speed_cps=t.typing_speed,
                              mouse_velocity_px_s=t.avg_mouse_velocity) for t in reversed(logs)]
    return BehaviorResponse(
        session_id=session_id, user_id=student.student_id, name=student.name,
        enrollment_status="COMPLETE" if complete else "ENROLLING",
        baseline_windows=len(vectors), baseline=baseline, windows=windows,
    )


@router.get("/threats", response_model=list[Threat])
def threats(hours: int = Query(24, ge=1, le=168), db: Session = Depends(get_db)):
    """Sessions that are not NORMAL, most severe and newest first. The model flags; a person decides."""
    rows = (db.query(ExamSession)
            .filter(ExamSession.security_state != "NORMAL",
                    ExamSession.last_seen_at >= _now() - timedelta(hours=hours))
            .order_by(ExamSession.last_seen_at.desc()).limit(200).all())
    order = {"critical": 0, "high": 1, "medium": 2}
    out = [Threat(session=s, severity=SEVERITY.get(s.security_state, "medium"),
                  detected_at=s.last_seen_at, reasons=s.explanations)
           for s in _summaries(db, rows)]
    return sorted(out, key=lambda t: order[t.severity])


@router.get("/audit", response_model=AuditPage)
def audit_log(
    action: str | None = Query(None, max_length=64),
    q: str | None = Query(None, max_length=64, description="Search actor, target or details"),
    before_id: int | None = Query(None, ge=1, description="Page: entries older than this ID"),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(AuditLog.actor.ilike(like), AuditLog.target.ilike(like), AuditLog.details.ilike(like)))
    if before_id:
        query = query.filter(AuditLog.id < before_id)
    rows = query.order_by(AuditLog.id.desc()).limit(limit + 1).all()
    more = len(rows) > limit
    rows = rows[:limit]
    return AuditPage(items=[_event(e) for e in rows], next_before_id=rows[-1].id if more and rows else None)


@router.get("/students", response_model=list[StudentSummary])
def students(q: str | None = Query(None, max_length=64), limit: int = Query(200, ge=1, le=1000),
             db: Session = Depends(get_db)):
    query = db.query(Student)
    if q:
        query = query.filter(or_(Student.student_id.ilike(f"%{q}%"), Student.name.ilike(f"%{q}%")))
    rows = query.order_by(Student.student_id).limit(limit).all()
    ids = [s.id for s in rows]
    profiles = {p.student_id: p for p in db.query(BehaviorProfile).filter(BehaviorProfile.student_id.in_(ids))}
    phrases = {p.student_id: p for p in db.query(PhraseTemplate).filter(PhraseTemplate.student_id.in_(ids))}
    buffered = dict(db.query(EnrollmentBuffer.student_id, func.count(EnrollmentBuffer.id))
                    .filter(EnrollmentBuffer.student_id.in_(ids)).group_by(EnrollmentBuffer.student_id).all())
    last = dict(db.query(ExamSession.student_id, func.max(ExamSession.start_time))
                .filter(ExamSession.student_id.in_(ids)).group_by(ExamSession.student_id).all())
    out = []
    for s in rows:
        p = profiles.get(s.id)
        complete = p is not None and p.enrollment_status != "ENROLLING"
        windows = (p.enrollment_count or 0) if complete else buffered.get(s.id, 0)
        status = "COMPLETE" if complete else ("ENROLLING" if windows else "NOT_STARTED")
        out.append(StudentSummary(
            user_id=s.student_id, name=s.name, has_password=bool(s.password_hash),
            enrollment_status=status, baseline_windows=windows,
            signature_samples=phrases[s.id].n_samples if s.id in phrases else 0,
            account_locked=s.review_locked_at is not None, account_lock_reason=s.review_lock_reason,
            last_session_at=last.get(s.id),
        ))
    return out


def policy_response(db: Session) -> PolicyResponse:
    updated_by, updated_at = policy.policy_meta(db)
    return PolicyResponse(**asdict(policy.get_policy(db)), updated_by=updated_by, updated_at=updated_at,
                          limits=policy.LIMITS)


@router.get("/policy", response_model=PolicyResponse)
def get_security_policy(db: Session = Depends(get_db)):
    """The policy in force. Change it with PUT /admin/policy (needs the admin PIN)."""
    return policy_response(db)
