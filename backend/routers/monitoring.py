"""Continuous verification: the browser posts raw key timings every few seconds.

The server turns them into features (timing_window), so a client can no longer
simply claim "my average hold time was 93 ms"."""
import logging

import crud
import timing_window
from api_models import FeatureResponse, SessionEndRequest, TimingWindowRequest
from audit_service import record_audit_event
from auth import verify_session_token
from config import settings
from database import get_db
from deps import client_ip, get_owned_session
from fastapi import APIRouter, Depends, HTTPException, Request
from metrics import metrics_collector
from policy import get_policy
from profile_matcher import compare_with_profile, compute_adaptive_threshold
from profile_service import ENROLLMENT_WINDOWS, update_student_profile
from rate_limit import limiter
from session_manager import delete_session, save_session
from sqlalchemy.orm import Session
from trust_engine import (
    calculate_trust_score,
    global_plausibility,
    has_usable_biometric_signal,
    is_step_up_required,
    looks_scripted,
    update_security_state,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["monitoring"])


def _evaluate(db: Session, student, features: dict, profile):
    """Score one window against the user's own baseline -> (trust, similarity, explanations)."""
    if not has_usable_biometric_signal(features):
        return 0.0, 0.0, ["INSUFFICIENT_SIGNAL: Insufficient biometric timing captured during window."]
    if student is None:
        return calculate_trust_score(features, 100.0), 100.0, []

    similarity, explanations = 100.0, []
    if profile and profile.enrollment_status in ("BASELINE_READY", "AUTHENTICATING"):
        similarity, explanations = compare_with_profile(db, profile, features_dict=features)
    else:
        explanations = ["Profile enrollment in progress — establishing behavioral baseline."]
    return calculate_trust_score(features, similarity), similarity, explanations


def effective_threshold(pol, per_student: float | None) -> float:
    """Policy threshold, shifted by the per-student adjustment (+/-15 around 50) if enabled."""
    shift = (per_student - 50.0) if (pol.adaptive_threshold and per_student is not None) else 0.0
    return round(min(95.0, max(5.0, pol.accept_threshold + shift)), 1)


def _lock_account(db: Session, session: dict, session_id: str, reason: str, ip: str) -> None:
    """A locked session also locks the account until an admin reviews it."""
    crud.lock_for_review(db, session["user_id"], reason)
    metrics_collector.record_session_lock()
    record_audit_event(db=db, actor="system", action="session_lock", target=session_id,
                       result="SUCCESS", details=f"{session['user_id']}: {reason}", ip_address=ip)


@router.post("/session/features", response_model=FeatureResponse)
@limiter.limit(settings.RATE_LIMIT_FEATURES)
def receive_features(
    request: Request,
    payload: TimingWindowRequest,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token),
):
    session = get_owned_session(payload.session_id, token_payload)

    # Each window must carry the nonce issued with the previous answer, so a captured
    # request can't be replayed.
    if not timing_window.nonce_matches(session, payload.nonce):
        raise HTTPException(status_code=409, detail="Stale or replayed window. Start a new session.")

    current_state = session.get("security_state", "NORMAL")
    if current_state == "LOCKED":
        return FeatureResponse(
            status="locked",
            message="Workstation Locked: Continuous security policy violations detected.",
            trust_score=0.0,
            security_state="LOCKED",
        )

    now = timing_window.clock()
    try:
        features = timing_window.ingest(session, [(k.down, k.up) for k in payload.keys], now)
    except timing_window.ImplausibleTimings as e:
        timing_window.issue_nonce(session, now)  # burn the nonce: no retrying the same window
        save_session(payload.session_id, session)
        record_audit_event(db=db, actor=session["user_id"], action="implausible_timings",
                           target=payload.session_id, result="FAILURE", details=str(e),
                           ip_address=client_ip(request))
        raise HTTPException(status_code=422, detail=f"Rejected key timings: {e}") from e

    features["avg_mouse_velocity_px_s"] = payload.avg_mouse_velocity_px_s
    features["click_count"] = payload.click_count
    features["session_duration_s"] = max(0.0, now - session.get("started_at", now))
    next_nonce = timing_window.issue_nonce(session, now)

    # No new keystrokes (the user paused) or too few overall: keep the current state
    # rather than re-scoring the same buffered keys again.
    if features["new_keys"] == 0 or not has_usable_biometric_signal(features):
        save_session(payload.session_id, session)
        crud.touch_exam_session(db, session.get("exam_session_id"))
        return FeatureResponse(
            status="insufficient_data",
            message="INSUFFICIENT_SIGNAL: No usable biometric timing collected during window. Security state preserved.",
            trust_score=session.get("last_trust_score", session.get("trust_score", 100.0)),
            security_state=current_state,
            explanations=["Insufficient biometric data captured during window."],
            next_nonce=next_nonce,
        )

    student = crud.get_student(db, session["user_id"])
    profile = crud.get_behavior_profile(db, student.id) if student else None

    # Scripted typing is locked at once - including during enrollment, so a bot
    # can never become someone's baseline.
    if looks_scripted(features):
        session["security_state"] = "LOCKED"
        save_session(payload.session_id, session)
        crud.touch_exam_session(db, session.get("exam_session_id"), state="LOCKED", trust=0.0,
                                explanations=["Key hold and gap times barely vary: scripted typing."])
        # Record the 0 so the session's trust history shows the drop (the profile's
        # feature history ignores scores under 50, so this can't poison the baseline).
        crud.create_trust_log(db=db, session_id=session["exam_session_id"], trust_score=0.0, decision_score=0.0,
                              avg_dwell=features["avg_dwell_time_ms"], avg_flight=features["avg_flight_time_ms"],
                              typing_speed=features["typing_speed_cps"],
                              avg_mouse_velocity=payload.avg_mouse_velocity_px_s)
        _lock_account(db, session, payload.session_id, "Scripted typing detected (near-constant key timing)",
                      client_ip(request))
        return FeatureResponse(
            status="locked",
            message="Workstation Locked: typing timing is too regular to come from a person.",
            trust_score=0.0,
            security_state="LOCKED",
            explanations=["Key hold and gap times barely vary, which scripts do and people don't."],
        )

    # Enrollment: the first windows build the personal baseline instead of being scored.
    if student and (profile is None or profile.enrollment_status == "ENROLLING"):
        profile = update_student_profile(
            db=db,
            student_id=student.id,
            avg_dwell_time=features["avg_dwell_time_ms"],
            avg_flight_time=features["avg_flight_time_ms"],
            typing_speed=features["typing_speed_cps"],
            mouse_velocity=features["avg_mouse_velocity_px_s"],
            is_enrollment_sample=True,
            features=features,
        )
        if profile is None or profile.enrollment_status == "ENROLLING":
            count = profile.enrollment_count if profile else 1
            sess_state = session.get("security_state", "NORMAL")
            enr_explanations = [f"Enrolling: {count} of {ENROLLMENT_WINDOWS} baseline windows."]
            if session.get("step_up_flagged"):
                enr_explanations.insert(0, "Typing signature failed — flagged for proctor review.")
            save_session(payload.session_id, session)
            crud.touch_exam_session(db, session.get("exam_session_id"), state=sess_state,
                                    explanations=enr_explanations)
            return FeatureResponse(
                status="enrolling",
                message=f"Enrollment in progress (Sample {count}/{ENROLLMENT_WINDOWS}). Establishing behavioral baseline.",
                trust_score=100.0,
                security_state=sess_state,
                explanations=[f"Enrollment phase active: {count}/{ENROLLMENT_WINDOWS} trusted observation windows collected."],
                next_nonce=next_nonce,
            )

    pol = get_policy(db)
    adaptive_threshold = effective_threshold(pol, compute_adaptive_threshold(db, profile) if profile else None)
    trust_score, similarity, explanations = _evaluate(db, student, features, profile)
    session["last_trust_score"] = trust_score
    metrics_collector.record_trust_score(trust_score)
    new_state = update_security_state(session, trust_score, adaptive_threshold=adaptive_threshold,
                                      escalate_after=pol.escalation_windows,
                                      deescalate_after=pol.deescalation_windows)

    # Adapt the baseline only if the poisoning shield allows it (high trust + similarity,
    # NORMAL state, several good windows in a row) - see profile_service.
    if student:
        update_student_profile(
            db=db,
            student_id=student.id,
            avg_dwell_time=features["avg_dwell_time_ms"],
            avg_flight_time=features["avg_flight_time_ms"],
            typing_speed=features["typing_speed_cps"],
            mouse_velocity=features["avg_mouse_velocity_px_s"],
            trust_score=trust_score,
            similarity_score=similarity,
            security_state=new_state,
            high_trust_count=session.get("high_trust_count", 0),
            features=features,
        )

    step_up = is_step_up_required(session)
    save_session(payload.session_id, session)
    persisted_explanations = explanations
    if session.get("step_up_flagged"):
        persisted_explanations = ["Typing signature failed — flagged for proctor review."] + list(explanations)
    crud.touch_exam_session(db, session.get("exam_session_id"), state=new_state, trust=trust_score,
                            low_windows=session.get("low_trust_count", 0), explanations=persisted_explanations)
    if new_state == "LOCKED" and current_state != "LOCKED":
        _lock_account(db, session, payload.session_id, "Trust stayed below the threshold through every risk level",
                      client_ip(request))
    crud.create_trust_log(
        db=db,
        session_id=session["exam_session_id"],
        trust_score=trust_score,
        decision_score=similarity,
        avg_dwell=features["avg_dwell_time_ms"],
        avg_flight=features["avg_flight_time_ms"],
        typing_speed=features["typing_speed_cps"],
        avg_mouse_velocity=features["avg_mouse_velocity_px_s"],
    )

    if new_state == "LOCKED":
        status, message = "locked", "Workstation Locked: Continuous security violations detected."
    elif step_up:
        status, message = "warning", "Step-Up Authentication Required."
    else:
        status, message = "success", "Features received successfully"
    return FeatureResponse(
        status=status,
        message=message,
        trust_score=trust_score,
        security_state=new_state,
        step_up_required=step_up,
        adaptive_threshold=adaptive_threshold,
        explanations=explanations,
        plausibility_score=global_plausibility(features),
        next_nonce=next_nonce,
    )


@router.post("/session/end")
@limiter.limit(settings.RATE_LIMIT_START)
def end_session(
    request: Request,
    payload: SessionEndRequest,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token),
):
    """Sign out of a monitored session (the dashboard then stops counting it as active)."""
    session = get_owned_session(payload.session_id, token_payload)
    crud.touch_exam_session(db, session.get("exam_session_id"), ended=True)
    delete_session(payload.session_id)
    record_audit_event(db=db, actor=session["user_id"], action="session_end", target=payload.session_id,
                       result="SUCCESS", details="Signed out.", ip_address=client_ip(request))
    return {"status": "ended"}
