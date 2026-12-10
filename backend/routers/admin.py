"""Administrator endpoints: trust-log history, force lock/unlock, CSV export, audit and retention."""
import csv
import io
import logging

import crud
import policy
from api_models import (
    AccountUnlockRequest,
    OverrideLockRequest,
    OverrideUnlockRequest,
    PolicyResponse,
    PolicyUpdateRequest,
)
from audit_service import record_audit_event, verify_audit_log_chain
from auth import verify_admin_token
from config import settings
from database import get_db
from db_models import AuditLog
from deps import admin_pin_ok, client_ip
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from metrics import metrics_collector
from rate_limit import limiter
from retention import enforce_data_retention_policy
from routers.dashboard import policy_response
from session_manager import get_session, save_session
from sqlalchemy import or_
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
router = APIRouter(tags=["admin"])


def _require_admin_pin(db: Session, pin: str | None, actor: str, action: str, target: str, ip: str, what: str):
    """Admin actions need both an admin token and the admin PIN; failures are audit-logged."""
    if not admin_pin_ok(pin):
        record_audit_event(db=db, actor=actor, action=action, target=target, result="FAILURE",
                           details=f"Invalid Admin PIN during {what}.", ip_address=ip)
        raise HTTPException(status_code=403, detail="Invalid Admin Security PIN")


def _log_rows(logs):
    return [
        {
            "timestamp": log.timestamp.isoformat() if log.timestamp else "",
            "student_id": student_id,
            "session_id": log.session_id,
            "trust_score": log.trust_score,
            "decision_score": log.decision_score,
            "avg_dwell": log.avg_dwell,
            "avg_flight": log.avg_flight,
            "typing_speed": log.typing_speed,
        }
        for log, student_id in logs
    ]


@router.get("/session/history")
@limiter.limit(settings.RATE_LIMIT_HISTORY)
def get_session_history(
    request: Request,
    x_admin_pin: str = Header(None),
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Latest 50 trust-log entries (admin token + X-Admin-PIN header)."""
    if not admin_pin_ok(x_admin_pin):
        raise HTTPException(status_code=403, detail="Invalid Admin Security PIN")
    return _log_rows(crud.get_security_audit_logs(db, limit=50))


@router.post("/session/override/lock")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def override_lock(
    request: Request,
    payload: OverrideLockRequest,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Force a session into LOCKED."""
    ip, actor = client_ip(request), admin_token.get("sub", "admin")
    _require_admin_pin(db, payload.admin_pin, actor, "admin_override", payload.session_id, ip, "force lock attempt")

    session = get_session(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")
    session["security_state"] = "LOCKED"
    save_session(payload.session_id, session)
    crud.lock_for_review(db, session["user_id"], "Locked by an administrator")
    crud.touch_exam_session(db, session.get("exam_session_id"), state="LOCKED",
                            explanations=["Locked by an administrator."])

    record_audit_event(db=db, actor=actor, action="session_lock", target=payload.session_id, result="SUCCESS",
                       details="Session forcibly locked by administrator.", ip_address=ip)
    metrics_collector.record_session_lock()
    metrics_collector.record_admin_override()
    logger.warning(f"[ADMIN OVERRIDE] Session {payload.session_id} forcibly LOCKED by administrator.")
    return {"status": "locked", "message": "Workstation forcibly locked by administrator.", "security_state": "LOCKED"}


@router.post("/session/override/unlock")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def override_unlock(
    request: Request,
    payload: OverrideUnlockRequest,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Clear a lock and return the session to NORMAL."""
    ip, actor = client_ip(request), admin_token.get("sub", "admin")
    _require_admin_pin(db, payload.admin_pin, actor, "admin_override", payload.session_id, ip, "emergency unlock attempt")

    session = get_session(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")
    session.update(
        security_state="NORMAL",
        low_trust_count=0,
        high_trust_count=0,
        trust_ewma=100.0,
        step_up_completed=True,
        step_up_flagged=False,
        step_up_failures=0,
        step_up_phrase_failures=0,
        last_trust_score=100.0,
    )
    session.pop("dwell_buffer", None)
    session.pop("flight_buffer", None)
    save_session(payload.session_id, session)
    crud.clear_review_lock(db, session["user_id"])
    crud.touch_exam_session(
        db,
        session.get("exam_session_id"),
        state="NORMAL",
        trust=100.0,
        low_windows=0,
        explanations=["Unlocked by an administrator."],
    )

    record_audit_event(db=db, actor=actor, action="session_unlock", target=payload.session_id, result="SUCCESS",
                       details="Session emergency unlock granted by administrator.", ip_address=ip)
    metrics_collector.record_admin_override()
    logger.info(f"[ADMIN OVERRIDE] Session {payload.session_id} unlocked by administrator.")
    return {"status": "success", "message": "Workstation lock cleared by administrator.", "security_state": "NORMAL"}


@router.post("/admin/accounts/unlock")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def unlock_account(
    request: Request,
    payload: AccountUnlockRequest,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Clear an account's review lock so the student can sign in again (e.g. after an ID check)."""
    ip, actor = client_ip(request), admin_token.get("sub", "admin")
    _require_admin_pin(db, payload.admin_pin, actor, "account_unlock", payload.user_id, ip, "account unlock attempt")
    if not crud.clear_review_lock(db, payload.user_id):
        raise HTTPException(status_code=404, detail="No locked account with that user ID")
    record_audit_event(db=db, actor=actor, action="account_unlock", target=payload.user_id, result="SUCCESS",
                       details="Account review lock cleared by administrator.", ip_address=ip)
    metrics_collector.record_admin_override()
    return {"status": "success", "message": "Account unlocked. The student can sign in again.", "user_id": payload.user_id}


@router.put("/admin/policy", response_model=PolicyResponse)
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def update_security_policy(
    request: Request,
    payload: PolicyUpdateRequest,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Change security policy settings. Applies to the next window, step-up or sign-in."""
    ip, actor = client_ip(request), admin_token.get("sub", "admin")
    _require_admin_pin(db, payload.admin_pin, actor, "policy_update", "security_policy", ip, "policy update")
    changes = payload.model_dump(exclude_none=True, exclude={"admin_pin"})
    try:
        _, diff = policy.update_policy(db, changes, actor)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e
    if diff:
        summary = ", ".join(f"{k} {old} -> {new}" for k, (old, new) in diff.items())
        record_audit_event(db=db, actor=actor, action="policy_update", target="security_policy",
                           result="SUCCESS", details=summary, ip_address=ip)
        logger.warning(f"[POLICY] {actor} changed: {summary}")
    return policy_response(db)


def _csv_cell(value) -> str:
    """Neutralise spreadsheet formulas: a cell starting with = + - @ is shown as text."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/session/export/csv")
@limiter.limit(settings.RATE_LIMIT_EXPORT)
def export_csv_report(
    request: Request,
    x_admin_pin: str = Header(None),
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Latest 200 trust-log entries as CSV."""
    ip, actor = client_ip(request), admin_token.get("sub", "admin")
    _require_admin_pin(db, x_admin_pin, actor, "export_generated", "audit_report.csv", ip, "CSV export")

    logs = crud.get_security_audit_logs(db, limit=200)
    record_audit_event(db=db, actor=actor, action="export_generated", target="audit_report.csv", result="SUCCESS",
                       details=f"Exported {len(logs)} audit log records.", ip_address=ip)

    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["Timestamp", "Student_ID", "Session_ID", "Trust_Score", "Decision_Score",
                     "Avg_Dwell_ms", "Avg_Flight_ms", "Typing_Speed_cps"])
    for log, student_id in logs:
        ts = log.timestamp.isoformat() if log.timestamp else ""
        writer.writerow([
            ts,
            _csv_cell(student_id),
            _csv_cell(log.session_id),
            f"{log.trust_score:.1f}",
            f"{log.decision_score:.3f}",
            f"{log.avg_dwell:.2f}",
            f"{log.avg_flight:.2f}",
            f"{log.typing_speed:.2f}",
        ])
    return Response(
        content=out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="trustguard_audit_report.csv"'},
    )


@router.get("/admin/audit/export")
@limiter.limit(settings.RATE_LIMIT_EXPORT)
def export_audit_log(
    request: Request,
    action: str | None = None,
    q: str | None = None,
    x_admin_pin: str = Header(None),
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Audit entries (newest first, up to 10,000) as CSV, with each entry's chain hash."""
    ip, actor = client_ip(request), admin_token.get("sub", "admin")
    _require_admin_pin(db, x_admin_pin, actor, "export_generated", "audit_log.csv", ip, "audit log export")
    query = db.query(AuditLog)
    if action:
        query = query.filter(AuditLog.action == action)
    if q:
        like = f"%{q[:64]}%"
        query = query.filter(or_(AuditLog.actor.ilike(like), AuditLog.target.ilike(like), AuditLog.details.ilike(like)))
    rows = query.order_by(AuditLog.id.desc()).limit(10_000).all()

    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "timestamp_utc", "actor", "action", "target", "result", "details", "ip_address",
                     "previous_hash", "event_hash"])
    for r in rows:
        writer.writerow([r.id, r.timestamp.isoformat() if r.timestamp else ""] + [
            _csv_cell(v) for v in (r.actor, r.action, r.target, r.result, r.details, r.ip_address)
        ] + [r.previous_hash, r.event_hash])
    record_audit_event(db=db, actor=actor, action="export_generated", target="audit_log.csv", result="SUCCESS",
                       details=f"Exported {len(rows)} audit entries.", ip_address=ip)
    return Response(content=out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="trustguard_audit_log.csv"'})


@router.get("/admin/audit/verify")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def verify_audit_chain_integrity(
    request: Request,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Recompute the SHA-256 hash chain over all audit events and report any break."""
    return verify_audit_log_chain(db)


@router.post("/admin/retention/clean")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def trigger_data_retention_cleanup(
    request: Request,
    x_admin_pin: str = Header(None),
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token),
):
    """Delete enrollment buffers and trust logs older than the retention period."""
    ip, actor = client_ip(request), admin_token.get("sub", "admin")
    _require_admin_pin(db, x_admin_pin, actor, "retention_cleanup", "trust_logs_and_buffers", ip, "data retention cleanup")
    result = enforce_data_retention_policy(db)
    record_audit_event(
        db=db,
        actor=actor,
        action="retention_cleanup",
        target="trust_logs_and_buffers",
        result="SUCCESS",
        details=f"Deleted {result['deleted_enrollment_buffers']} enrollment buffers and {result['deleted_trust_logs']} trust logs.",
        ip_address=ip,
    )
    return result
