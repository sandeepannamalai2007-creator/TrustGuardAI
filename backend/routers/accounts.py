"""Registration, sign-in (which starts a monitored session) and admin login."""
import logging
from datetime import UTC, datetime, timedelta

import crud
from api_models import (
    AdminLoginRequest,
    RegisterRequest,
    RegisterResponse,
    StartSessionRequest,
    StartSessionResponse,
)
from audit_service import record_audit_event
from auth import create_access_token
from config import settings
from database import get_db
from db_models import AuditLog
from deps import admin_pin_ok, client_ip
from fastapi import APIRouter, Depends, HTTPException, Request
from metrics import metrics_collector
from passwords import burn_time, hash_secret, verify_secret
from policy import get_policy
from rate_limit import limiter
from session_manager import create_session, set_exam_session_id
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
router = APIRouter(tags=["accounts"])

# Per-account brute-force protection (on top of the per-IP rate limit):
# after this many consecutive wrong passwords the account is locked for a while.


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)  # DB stores naive UTC


def _admin_lockout_remaining_minutes(db: Session, ip: str, max_failures: int, lockout_minutes: int) -> int | None:
    """Block repeated wrong admin PIN attempts using recent AuditLog failures."""
    cutoff = _now() - timedelta(minutes=lockout_minutes)
    recent = (
        db.query(AuditLog)
        .filter(
            AuditLog.action == "admin_login",
            AuditLog.ip_address == ip,
            AuditLog.timestamp >= cutoff,
        )
        .order_by(AuditLog.id.desc())
        .limit(max_failures)
        .all()
    )
    failures = 0
    for entry in recent:
        if entry.result == "SUCCESS":
            break
        if entry.result == "FAILURE":
            failures += 1
    if failures < max_failures:
        return None
    latest_ts = recent[0].timestamp
    if latest_ts.tzinfo is not None:
        latest_ts = latest_ts.replace(tzinfo=None)
    remaining_s = (latest_ts + timedelta(minutes=lockout_minutes) - _now()).total_seconds()
    return max(1, int(remaining_s // 60) + 1)


@router.post("/auth/register", response_model=RegisterResponse, status_code=201)
@limiter.limit(settings.RATE_LIMIT_AUTH)
def register(request: Request, payload: RegisterRequest, db: Session = Depends(get_db)):
    """Create an account: a password for sign-in plus a personal step-up PIN.

    Accounts created before sign-in existed have no password yet; the first
    registration for such a user ID claims it (recorded in the audit log).
    """
    if payload.password.lower() == payload.user_id.lower():
        raise HTTPException(status_code=422, detail="Password must not be the same as the user ID")

    student = crud.get_student(db, payload.user_id)
    if student is not None and student.password_hash:
        raise HTTPException(status_code=409, detail="User ID is already taken")

    claimed_legacy = student is not None
    if student is None:
        student = crud.create_student(
            db=db,
            student_id=payload.user_id,
            name=payload.user_id,
            email=f"{payload.user_id}@trustguard.local",
        )
    crud.set_student_credentials(db, student, hash_secret(payload.password), hash_secret(payload.step_up_pin))

    record_audit_event(
        db=db,
        actor=payload.user_id,
        action="register",
        target=payload.user_id,
        result="SUCCESS",
        details="Claimed pre-existing account without credentials." if claimed_legacy else "Account created.",
        ip_address=client_ip(request),
    )
    return RegisterResponse(status="created", user_id=payload.user_id)


@router.post("/session/start", response_model=StartSessionResponse)
@limiter.limit(settings.RATE_LIMIT_START)
def start_session(request: Request, payload: StartSessionRequest, db: Session = Depends(get_db)):
    """Sign in with user ID + password and start a monitored session."""
    ip = client_ip(request)
    student = crud.get_student(db, payload.user_id)

    if student is not None and student.locked_until and student.locked_until > _now():
        minutes = max(1, int((student.locked_until - _now()).total_seconds() // 60) + 1)
        record_audit_event(db=db, actor=payload.user_id, action="login", target="session_start",
                           result="FAILURE", details="Sign-in attempt while account temporarily locked.", ip_address=ip)
        raise HTTPException(status_code=429, detail=f"Too many failed sign-in attempts. Try again in {minutes} minutes.")

    if student is None or not student.password_hash:
        burn_time(payload.password)  # same response time whether or not the user exists
        ok = False
    else:
        ok = verify_secret(payload.password, student.password_hash)

    pol = get_policy(db)
    if not ok:
        details = "Invalid user ID or password."
        if student is not None and student.password_hash:
            failures = crud.record_failed_login(db, student, pol.max_failed_logins,
                                                _now() + timedelta(minutes=pol.login_lockout_minutes))
            if failures >= pol.max_failed_logins:
                details += f" Account locked for {pol.login_lockout_minutes} minutes after {failures} failures."
        record_audit_event(db=db, actor=payload.user_id, action="login", target="session_start",
                           result="FAILURE", details=details, ip_address=ip)
        metrics_collector.record_auth_failure()
        # One generic message: never reveal whether the user ID exists.
        raise HTTPException(status_code=401, detail="Invalid user ID or password")

    crud.reset_failed_logins(db, student)
    if student.review_locked_at is not None:
        record_audit_event(db=db, actor=payload.user_id, action="login", target="session_start",
                           result="FAILURE", details="Sign-in refused: account locked for review.", ip_address=ip)
        raise HTTPException(
            status_code=423,
            detail="Your account is locked for review after a security check failed. "
                   "Ask an invigilator or administrator to unlock it.",
        )

    # Carry unresolved SUSPICIOUS/HIGH_RISK state across sign-ins within the session timeout
    # so refreshing or signing out cannot reset risk escalation without step-up verification.
    carry_state = "NORMAL"
    carry_low = 0
    carry_flagged = False
    latest = crud.latest_exam_session(db, student.id)
    if latest is not None and latest.security_state in ("SUSPICIOUS", "HIGH_RISK") and latest.last_seen_at is not None:
        last_seen = latest.last_seen_at.replace(tzinfo=None) if latest.last_seen_at.tzinfo else latest.last_seen_at
        if last_seen >= _now() - timedelta(minutes=pol.session_timeout_minutes):
            carry_state = latest.security_state
            carry_low = int(latest.low_windows or 0)
            carry_flagged = carry_state == "HIGH_RISK" and "flagged for proctor" in (latest.last_explanations or "").lower()

    session = create_session(
        payload.user_id,
        payload.demo_mode,
        ttl_seconds=pol.session_timeout_minutes * 60,
        security_state=carry_state,
        low_trust_count=carry_low,
        step_up_flagged=carry_flagged,
    )
    # DB-backed exam session so trust logs can be tied back to this session.
    exam_session = crud.create_exam_session(
        db,
        student.id,
        session_uuid=session["session_id"],
        user_agent=request.headers.get("user-agent"),
        security_state=carry_state,
        low_windows=carry_low,
    )
    if carry_flagged:
        crud.touch_exam_session(
            db,
            exam_session.id,
            explanations=["Typing signature failed — flagged for proctor review."],
        )
    set_exam_session_id(session["session_id"], exam_session.id)

    access_token = create_access_token(
        data={"sub": payload.user_id, "session_id": session["session_id"], "role": "user"},
        expires_delta=timedelta(minutes=pol.session_timeout_minutes),
    )
    record_audit_event(
        db=db,
        actor=payload.user_id,
        action="login",
        target=session["session_id"],
        result="SUCCESS",
        details="Session started (role=user)"
                + (f", carried {carry_state} state." if carry_state != "NORMAL" else "."),
        ip_address=ip,
    )

    return StartSessionResponse(
        session_id=session["session_id"],
        status=session["status"],
        message="Session started successfully",
        access_token=access_token,
        token_type="bearer",
        window_nonce=session["window_nonce"],
        security_state=carry_state,
        step_up_required=carry_state in ("SUSPICIOUS", "HIGH_RISK") and not carry_flagged,
    )


@router.post("/admin/login")
@limiter.limit(settings.RATE_LIMIT_AUTH)
def admin_login(request: Request, payload: AdminLoginRequest, db: Session = Depends(get_db)):
    """Issue an admin-scoped token in exchange for the admin PIN."""
    ip = client_ip(request)
    pol = get_policy(db)
    wait_minutes = _admin_lockout_remaining_minutes(db, ip, pol.max_failed_logins, pol.login_lockout_minutes)
    if wait_minutes is not None:
        record_audit_event(db=db, actor="unknown_admin_attempt", action="admin_login", target="system_admin",
                           result="FAILURE", details="Admin sign-in blocked during brute-force lockout.", ip_address=ip)
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed admin PIN attempts. Try again in {wait_minutes} minutes.",
        )

    if not admin_pin_ok(payload.admin_pin):
        record_audit_event(db=db, actor="unknown_admin_attempt", action="admin_login", target="system_admin",
                           result="FAILURE", details="Invalid Admin Security PIN submitted.", ip_address=ip)
        metrics_collector.record_auth_failure()
        raise HTTPException(status_code=403, detail="Invalid Admin Security PIN")

    access_token = create_access_token(
        data={"sub": "admin", "session_id": "admin_session", "role": "admin"},
        expires_delta=timedelta(minutes=pol.session_timeout_minutes),
    )
    record_audit_event(db=db, actor="admin", action="admin_login", target="system_admin",
                       result="SUCCESS", details="Admin authentication token generated successfully.", ip_address=ip)
    return {"access_token": access_token, "token_type": "bearer", "role": "admin"}
