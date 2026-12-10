"""Step-up re-authentication and the typing-signature (fixed phrase) template."""
import json
import logging

import crud
from api_models import (
    PhraseEnrollRequest,
    PhraseEnrollResponse,
    PhraseStatusResponse,
    StepUpVerifyRequest,
)
from audit_service import record_audit_event
from auth import verify_session_token
from config import settings
from database import get_db
from deps import client_ip, get_owned_session
from fastapi import APIRouter, Depends, HTTPException, Request
from metrics import metrics_collector
from passwords import verify_secret
from policy import get_policy
from rate_limit import limiter
from session_manager import save_session
from sqlalchemy.orm import Session

from ml import verifier
from ml.features import DEFAULT_PHRASE, PhraseError, phrase_vector

logger = logging.getLogger(__name__)
router = APIRouter(tags=["verification"])

PHRASE_MIN_ATTEMPTS = 10
PHRASE_ACCEPT_THRESHOLD = 52.0
REQUIRED_STEP_UP_PHRASE_REPS = 2
# Accepted step-up attempts are added to the phrase template (newest MAX_PHRASE_SAMPLES
# kept), so it follows the user's typing over time. On the CMU benchmark this cuts
# false accepts from 33.8% to 20.4% after 50 attempts (ml/benchmark.py).
PHRASE_ADAPT_THRESHOLD = PHRASE_ACCEPT_THRESHOLD
MAX_PHRASE_SAMPLES = 60


@router.post("/session/step-up/verify")
@limiter.limit(settings.RATE_LIMIT_AUTH)
def verify_step_up(
    request: Request,
    payload: StepUpVerifyRequest,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token),
):
    """Prove it's you: 2 consecutive typed attempts at your phrase, or your personal PIN.

    Repeated failed phrase checks flag the session HIGH_RISK for a proctor rather than locking out
    genuine typists; wrong PIN attempts lock the session (default 2 tries per policy).
    """
    ip = client_ip(request)
    actor = token_payload.get("sub", "unknown")

    try:
        session = get_owned_session(payload.session_id, token_payload)
    except HTTPException as e:
        if e.status_code == 403:
            record_audit_event(db=db, actor=actor, action="step_up_failure", target=payload.session_id,
                               result="FAILURE", details=e.detail, ip_address=ip)
            metrics_collector.record_step_up_failure()
        raise

    if session.get("security_state") == "LOCKED":
        raise HTTPException(status_code=423, detail="Workstation is locked. An administrator must unlock it.")

    student = crud.get_student(db, session["user_id"])

    def fail_pin(details: str, http_detail: str, status_code: int = 401):
        # Repeated wrong PINs lock the workstation instead of allowing brute-forcing.
        failures = session.get("step_up_failures", 0) + 1
        session["step_up_failures"] = failures
        lock_explanations = None
        if failures >= get_policy(db).max_step_up_failures:
            session["security_state"] = "LOCKED"
            crud.lock_for_review(db, session["user_id"], f"{failures} failed step-up attempts")
            metrics_collector.record_session_lock()
            lock_msg = f"Locked after {failures} failed step-up attempts."
            lock_explanations = [lock_msg]
            details += f" {lock_msg}"
            http_detail = "Too many failed step-up attempts. Workstation locked; an administrator must unlock it."
            status_code = 423
        save_session(payload.session_id, session)
        crud.touch_exam_session(
            db,
            session.get("exam_session_id"),
            state=session["security_state"],
            explanations=lock_explanations,
        )
        record_audit_event(db=db, actor=actor, action="step_up_failure", target=payload.session_id,
                           result="FAILURE", details=details, ip_address=ip)
        metrics_collector.record_step_up_failure()
        raise HTTPException(status_code=status_code, detail=http_detail)

    def fail_or_flag_phrase(details: str, http_detail: str, status_code: int = 401):
        # Repeated failed phrase attempts flag the session for a proctor instead of
        # locking out genuine typists ("the model flags, a person decides").
        failures = session.get("step_up_phrase_failures", 0) + 1
        session["step_up_phrase_failures"] = failures
        if failures >= get_policy(db).max_step_up_failures:
            session.update(
                security_state="HIGH_RISK",
                step_up_flagged=True,
                step_up_completed=False,
                low_trust_count=0,
                high_trust_count=0,
            )
            flag_msg = f"Typing signature failed {failures} times — flagged for proctor review."
            save_session(payload.session_id, session)
            crud.touch_exam_session(
                db,
                session.get("exam_session_id"),
                state="HIGH_RISK",
                explanations=[flag_msg],
            )
            record_audit_event(
                db=db,
                actor=actor,
                action="step_up_failure",
                target=payload.session_id,
                result="FAILURE",
                details=f"{details} {flag_msg}",
                ip_address=ip,
            )
            metrics_collector.record_step_up_failure()
            logger.warning(f"[SECURITY] Session {payload.session_id} flagged HIGH_RISK for proctor review after {failures} failed phrase checks.")
            return {
                "status": "flagged",
                "message": "Typing signature did not match — session flagged for proctor review. Enter your personal step-up PIN to clear now, or continue while an invigilator reviews.",
                "security_state": "HIGH_RISK",
                "flagged_for_proctor": True,
            }
        save_session(payload.session_id, session)
        crud.touch_exam_session(db, session.get("exam_session_id"), state=session["security_state"])
        record_audit_event(db=db, actor=actor, action="step_up_failure", target=payload.session_id,
                           result="FAILURE", details=details, ip_address=ip)
        metrics_collector.record_step_up_failure()
        raise HTTPException(status_code=status_code, detail=http_detail)

    if payload.phrase_attempts is not None:
        if session.get("step_up_flagged"):
            raise HTTPException(
                status_code=409,
                detail="Typing signature checks exhausted — session is flagged for proctor review. Use your step-up PIN or wait for an invigilator.",
            )
        if len(payload.phrase_attempts) < REQUIRED_STEP_UP_PHRASE_REPS:
            raise HTTPException(
                status_code=422,
                detail=f"Signature phrase verification requires {REQUIRED_STEP_UP_PHRASE_REPS} consecutive attempts",
            )
        row = crud.get_phrase_template(db, student.id) if student else None
        if row is None:
            raise HTTPException(status_code=409, detail="No typing signature enrolled for this user")
        tpl = verifier.Template.from_dict(json.loads(row.template))
        vectors, scores = [], []
        for attempt in payload.phrase_attempts:
            try:
                x = phrase_vector([e.model_dump() for e in attempt], row.phrase)
            except PhraseError as e:
                return fail_or_flag_phrase(f"Invalid typing-signature attempt: {e}", f"Typing attempt rejected: {e}", 422)
            vectors.append(x)
            scores.append(verifier.similarity(tpl, x))
        min_score = min(scores)
        if min_score < PHRASE_ACCEPT_THRESHOLD:
            return fail_or_flag_phrase(
                f"Typing signature mismatch (min similarity {min_score:.1f} < {PHRASE_ACCEPT_THRESHOLD:.0f} across {len(scores)} attempts).",
                f"Typing signature did not match (lowest similarity {min_score:.0f}/100)",
            )
        for x, s in zip(vectors, scores):
            if s >= PHRASE_ADAPT_THRESHOLD:
                _adapt_phrase_template(db, row, x)
                row = crud.get_phrase_template(db, student.id)
        avg_score = sum(scores) / len(scores)
        method = f"typing signature ({len(scores)}x avg {avg_score:.1f})"
    elif payload.phrase_attempt is not None:
        raise HTTPException(
            status_code=422,
            detail=f"Signature phrase verification requires {REQUIRED_STEP_UP_PHRASE_REPS} consecutive attempts via phrase_attempts",
        )
    elif payload.pin is not None:
        if not verify_secret(payload.pin, student.pin_hash if student else None):
            fail_pin("Invalid step-up PIN.", "Invalid step-up PIN")
        method = "PIN"
    else:
        raise HTTPException(status_code=422, detail="Provide either phrase_attempts or pin")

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
    crud.touch_exam_session(
        db,
        session.get("exam_session_id"),
        state="NORMAL",
        trust=100.0,
        low_windows=0,
        explanations=[f"Step-up verified via {method}."],
    )
    record_audit_event(db=db, actor=actor, action="step_up_success", target=payload.session_id, result="SUCCESS",
                       details=f"Step-Up re-authentication succeeded via {method}. Workstation restored to NORMAL.",
                       ip_address=ip)
    logger.info(f"[SECURITY] Step-up succeeded for session {payload.session_id} via {method}")
    return {
        "status": "success",
        "message": "Step-Up verification successful. Workstation status restored to NORMAL.",
        "security_state": "NORMAL",
        "method": method,
    }


def _adapt_phrase_template(db: Session, row, x) -> None:
    """Add a confidently accepted attempt to the template and refit it."""
    samples = json.loads(row.samples) if row.samples else []
    if not samples:  # template enrolled before samples were stored: nothing to refit from
        return
    samples = (samples + [x.tolist()])[-MAX_PHRASE_SAMPLES:]
    template = verifier.fit(samples, margin=verifier.PHRASE_MARGIN)
    crud.save_phrase_template(db, row.student_id, row.phrase, template.to_dict(), len(samples), samples)


@router.get("/biometrics/phrase/status", response_model=PhraseStatusResponse)
def phrase_status(
    session_id: str,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token),
):
    session = get_owned_session(session_id, token_payload)
    student = crud.get_student(db, session["user_id"])
    row = crud.get_phrase_template(db, student.id) if student else None
    return PhraseStatusResponse(
        enrolled=row is not None,
        phrase=row.phrase if row else DEFAULT_PHRASE,
        n_samples=row.n_samples if row else 0,
        min_attempts=PHRASE_MIN_ATTEMPTS,
    )


@router.post("/biometrics/phrase/enroll", response_model=PhraseEnrollResponse)
@limiter.limit(settings.RATE_LIMIT_AUTH)
def enroll_phrase(
    request: Request,
    payload: PhraseEnrollRequest,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token),
):
    """Build the user's typing-signature template from repeated attempts at the phrase.

    Replacing an existing template is only allowed from a session in NORMAL state,
    so a session that is already under suspicion cannot re-enroll someone else's typing.
    """
    session = get_owned_session(payload.session_id, token_payload)
    student = crud.get_student(db, session["user_id"])
    if student is None:
        raise HTTPException(status_code=404, detail="Unknown user")

    if crud.get_phrase_template(db, student.id) is not None:
        if not payload.replace:
            raise HTTPException(status_code=409, detail="Typing signature already enrolled (set replace=true to re-enroll)")
        if session.get("security_state", "NORMAL") != "NORMAL":
            raise HTTPException(status_code=403, detail="Re-enrollment is only allowed while the session is in NORMAL state")

    vectors, rejected = [], 0
    for attempt in payload.attempts:
        try:
            vectors.append(phrase_vector([e.model_dump() for e in attempt], DEFAULT_PHRASE).tolist())
        except PhraseError:
            rejected += 1
    if len(vectors) < PHRASE_MIN_ATTEMPTS:
        raise HTTPException(
            status_code=422,
            detail=f"Need at least {PHRASE_MIN_ATTEMPTS} valid attempts at '{DEFAULT_PHRASE}' (got {len(vectors)})",
        )

    template = verifier.fit(vectors, margin=verifier.PHRASE_MARGIN)
    crud.save_phrase_template(db, student.id, DEFAULT_PHRASE, template.to_dict(), len(vectors), vectors)
    record_audit_event(db=db, actor=student.student_id, action="phrase_enrolled", target=payload.session_id,
                       result="SUCCESS", details=f"Typing signature enrolled from {len(vectors)} attempts ({rejected} rejected).",
                       ip_address=client_ip(request))
    return PhraseEnrollResponse(status="enrolled", phrase=DEFAULT_PHRASE, n_samples=len(vectors), rejected_attempts=rejected)
