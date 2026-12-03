"""Continuous verification: the browser posts one feature window every few seconds."""
import logging

import crud
from api_models import FeatureRequest, FeatureResponse
from auth import verify_session_token
from database import get_db
from deps import get_owned_session
from fastapi import APIRouter, Depends, HTTPException
from metrics import metrics_collector
from profile_matcher import compare_with_profile, compute_adaptive_threshold
from profile_service import ENROLLMENT_WINDOWS, update_student_profile
from session_manager import add_features, get_session, save_session
from sqlalchemy.orm import Session
from trust_engine import (
    calculate_trust_score,
    global_plausibility,
    has_usable_biometric_signal,
    is_step_up_required,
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


@router.post("/session/features", response_model=FeatureResponse)
def receive_features(
    request: FeatureRequest,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token),
):
    session = get_owned_session(request.session_id, token_payload)
    features = request.model_dump()

    current_state = session.get("security_state", "NORMAL")
    if current_state == "LOCKED":
        return FeatureResponse(
            status="locked",
            message="Workstation Locked: Continuous security policy violations detected.",
            trust_score=0.0,
            security_state="LOCKED",
        )

    if not add_features(request.session_id, features):
        raise HTTPException(status_code=404, detail="Invalid Session ID")
    session = get_session(request.session_id)

    # No usable keystrokes in this window (e.g. the user paused): keep the current state.
    if not has_usable_biometric_signal(features):
        return FeatureResponse(
            status="insufficient_data",
            message="INSUFFICIENT_SIGNAL: No usable biometric timing collected during window. Security state preserved.",
            trust_score=session.get("last_trust_score", 50.0),
            security_state=current_state,
            explanations=["Insufficient biometric data captured during window."],
        )

    student = crud.get_student(db, session["user_id"])
    profile = crud.get_behavior_profile(db, student.id) if student else None

    # Enrollment: the first windows build the personal baseline instead of being scored.
    if student and (profile is None or profile.enrollment_status == "ENROLLING"):
        profile = update_student_profile(
            db=db,
            student_id=student.id,
            avg_dwell_time=request.avg_dwell_time_ms,
            avg_flight_time=request.avg_flight_time_ms,
            typing_speed=request.typing_speed_cps,
            mouse_velocity=request.avg_mouse_velocity_px_s,
            is_enrollment_sample=True,
            features=features,
        )
        if profile is None or profile.enrollment_status == "ENROLLING":
            count = profile.enrollment_count if profile else 1
            save_session(request.session_id, session)
            return FeatureResponse(
                status="enrolling",
                message=f"Enrollment in progress (Sample {count}/{ENROLLMENT_WINDOWS}). Establishing behavioral baseline.",
                trust_score=100.0,
                security_state="NORMAL",
                explanations=[f"Enrollment phase active: {count}/{ENROLLMENT_WINDOWS} trusted observation windows collected."],
            )

    adaptive_threshold = compute_adaptive_threshold(db, profile) if profile else 50.0
    trust_score, similarity, explanations = _evaluate(db, student, features, profile)
    session["last_trust_score"] = trust_score
    metrics_collector.record_trust_score(trust_score)
    new_state = update_security_state(session, trust_score, adaptive_threshold=adaptive_threshold)

    # Adapt the baseline only if the poisoning shield allows it (high trust + similarity,
    # NORMAL state, several good windows in a row) - see profile_service.
    if student:
        update_student_profile(
            db=db,
            student_id=student.id,
            avg_dwell_time=request.avg_dwell_time_ms,
            avg_flight_time=request.avg_flight_time_ms,
            typing_speed=request.typing_speed_cps,
            mouse_velocity=request.avg_mouse_velocity_px_s,
            trust_score=trust_score,
            similarity_score=similarity,
            security_state=new_state,
            high_trust_count=session.get("high_trust_count", 0),
            features=features,
        )

    step_up = is_step_up_required(session)
    save_session(request.session_id, session)
    crud.create_trust_log(
        db=db,
        session_id=session["exam_session_id"],
        trust_score=trust_score,
        decision_score=similarity,
        avg_dwell=request.avg_dwell_time_ms,
        avg_flight=request.avg_flight_time_ms,
        typing_speed=request.typing_speed_cps,
        avg_mouse_velocity=request.avg_mouse_velocity_px_s,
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
    )
