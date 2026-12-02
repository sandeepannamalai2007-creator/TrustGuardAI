import json
import logging
import os
import sys
import uuid
from datetime import UTC, datetime

from audit_service import record_audit_event, verify_audit_log_chain
from logging_config import setup_structured_logging
from retention import enforce_data_retention_policy

# Initialize production-grade structured JSON logging
setup_structured_logging()

import crud
from api_models import (
    AdminLoginRequest,
    FeatureRequest,
    FeatureResponse,
    OverrideLockRequest,
    OverrideUnlockRequest,
    PhraseEnrollRequest,
    PhraseEnrollResponse,
    PhraseStatusResponse,
    RegisterRequest,
    RegisterResponse,
    StartSessionRequest,
    StartSessionResponse,
    StepUpVerifyRequest,
    StudentCreate,
    StudentResponse,
)
from auth import (
    create_access_token,
    decode_access_token,
    verify_admin_token,
    verify_session_token,
)
from config import settings, validate_production_config
from database import get_db
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.httpsredirect import HTTPSRedirectMiddleware
from metrics import MetricsMiddleware, metrics_collector
from passwords import burn_time, hash_secret, verify_secret
from profile_matcher import compare_with_profile, compute_adaptive_threshold
from profile_service import update_student_profile
from session_manager import (
    add_features,
    create_session,
    get_session,
    prune_expired_sessions,
    save_session,
    set_exam_session_id,
)
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from sqlalchemy.orm import Session
from trust_engine import (
    calculate_trust_score,
    global_plausibility,
    has_usable_biometric_signal,
    is_step_up_required,
    update_security_state,
)

if os.path.join(os.path.dirname(__file__), '..') not in sys.path:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
from ml import verifier
from ml.features import DEFAULT_PHRASE, PhraseError, phrase_vector

logger = logging.getLogger(__name__)
ADMIN_PIN = settings.ADMIN_PIN

def get_identifier_and_ip(request: Request) -> str:
    """
    🔴 Item 1: Rate-limit key generator combining client IP + user/session identity.
    Only trusts forwarded headers (X-Forwarded-For, X-Real-IP) if socket IP is in settings.TRUSTED_PROXIES.
    """
    socket_ip = request.client.host if request.client else "127.0.0.1"
    is_trusted = (
        "*" in settings.TRUSTED_PROXIES
        or socket_ip in settings.TRUSTED_PROXIES
    )

    if is_trusted:
        client_ip = (
            request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
            or request.headers.get("X-Real-IP", "").strip()
            or socket_ip
        )
    else:
        client_ip = socket_ip

    session_id = request.headers.get("X-Session-ID") or request.query_params.get("session_id", "")
    auth_header = request.headers.get("Authorization", "")
    user_id = ""
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ")[1]
        try:
            payload = decode_access_token(token)
            user_id = payload.get("sub", "")
            session_id = session_id or payload.get("session_id", "")
        except Exception as e:  # noqa: BLE001
            logger.debug(f"Rate limiter could not decode token: {e}")

    identity = user_id or session_id or "anonymous"
    return f"{client_ip}:{identity}"


storage_uri = settings.get_redis_url() if (settings.REDIS_HOST and settings.ENV.lower() == "production") else "memory://"
limiter = Limiter(key_func=get_identifier_and_ip, storage_uri=storage_uri)


from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 🔴 Items 1 & 2: Validate production config at startup
    validate_production_config(settings)

    if settings.ADMIN_PIN == "1234":
        logger.critical("[SECURITY WARNING] TRUSTGUARD_ADMIN_PIN is using default '1234'. Set this env var before production deployment.")
    if "change-in-production" in settings.JWT_SECRET_KEY:
        logger.critical("[SECURITY WARNING] TRUSTGUARD_JWT_SECRET is using default key. Set this env var before production deployment.")
    yield

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    lifespan=lifespan
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

import redis
from fastapi.responses import JSONResponse


# 🔴 Fail-Closed Policy: If Redis rate limiter fails at runtime in production, fail closed for security
@app.exception_handler(redis.RedisError)
async def redis_exception_handler(request: Request, exc: redis.RedisError):
    logger.error(f"[FAIL-CLOSED SECURITY] Redis backend error encountered: {exc}")
    if settings.ENV.lower() == "production":
        return JSONResponse(
            status_code=503,
            content={
                "error": "RateLimitingServiceUnavailable",
                "message": "Security policy enforces fail-closed behavior for rate-limited operations when Redis is unavailable.",
                "detail": "Service temporarily unavailable. Please retry shortly."
            }
        )
    return JSONResponse(
        status_code=500,
        content={"error": "RedisError", "detail": str(exc)}
    )


# 🔴 Global Controlled Exception Handler: Never leak stack traces, file paths, DB errors, or secrets
@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    request_id = getattr(request.state, "request_id", str(uuid.uuid4()))
    logger.exception(
        f"[UNHANDLED EXCEPTION] Request ID: {request_id} Path: {request.url.path} Error: {exc}"
    )
    return JSONResponse(
        status_code=500,
        content={
            "error": "Internal server error",
            "message": "An unexpected server error occurred.",
            "request_id": request_id,
        },
    )


# 🔴 Request Correlation ID & Payload Size Limit (Max 1MB) Middleware
MAX_PAYLOAD_BYTES = 1024 * 1024  # 1MB limit


@app.middleware("http")
async def request_correlation_and_payload_limit_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    request.state.request_id = request_id

    content_length = request.headers.get("Content-Length")
    if content_length and int(content_length) > MAX_PAYLOAD_BYTES:
        return JSONResponse(
            status_code=413,
            content={
                "error": "PayloadTooLarge",
                "message": f"Request body size exceeds maximum limit of {MAX_PAYLOAD_BYTES} bytes.",
                "request_id": request_id,
            },
        )

    response: Response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


app.add_middleware(MetricsMiddleware)



if settings.ENABLE_HTTPS_REDIRECT:
    app.add_middleware(HTTPSRedirectMiddleware)

# 🔴 Item 3: Tighten CORS in production (exclude 'null' and '*')
allowed_origins = [o for o in settings.ALLOWED_ORIGINS if o != "null" and o != "*"] if settings.ENV.lower() == "production" else settings.ALLOWED_ORIGINS

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Admin-PIN", "Authorization"],
)


# 🔴 Item 4: Security HTTP Response Headers Middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none';"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    if settings.ENABLE_HTTPS_REDIRECT or request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# 🔴 Item 6: Liveness and Readiness Health Probes
@app.get("/live")
def liveness_probe():
    """Liveness probe: verifies process execution."""
    return {"status": "alive", "timestamp": datetime.now(UTC).isoformat()}




@app.get("/ready")
def readiness_probe(db: Session = Depends(get_db)):
    """
    🔴 Item 2: Readiness probe: verifies database connectivity, ML model scoring, and Redis connection.
    """
    prune_expired_sessions()
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as e:  # noqa: BLE001
        logger.error(f"Database readiness check failed: {e}")

    ml_ok = False
    try:
        from ml.predictor import predict_trust_score
        # Dry run of the global plausibility model (monitoring signal).
        sample = {"avg_dwell_time_ms": 110.0, "std_dwell_time_ms": 25.0, "avg_flight_time_ms": 150.0,
                  "std_flight_time_ms": 60.0, "typing_speed_cps": 4.5, "pause_frequency": 3.0}
        ml_ok = 0 <= predict_trust_score(sample) <= 100
    except Exception as e:  # noqa: BLE001
        logger.error(f"ML model readiness dry-run scoring failed: {e}")

    redis_ok = True
    if settings.ENV.lower() == "production":
        try:
            import redis
            r_client = redis.Redis.from_url(settings.get_redis_url(), socket_timeout=2)
            r_client.ping()
        except Exception as e:  # noqa: BLE001
            logger.error(f"Redis readiness ping check failed: {e}")
            redis_ok = False

    status_code = 200 if (db_ok and ml_ok and redis_ok) else 503
    payload = {
        "status": "ready" if status_code == 200 else "unready",
        "database": "connected" if db_ok else "disconnected",
        "ml_model": "loaded" if ml_ok else "unloaded",
        "redis": "connected" if redis_ok else "disconnected",
        "timestamp": datetime.now(UTC).isoformat()
    }
    if status_code != 200:
        raise HTTPException(status_code=503, detail=payload)
    return payload




@app.get("/health")
def health(db: Session = Depends(get_db)):
    """Backward compatible alias to /ready probe."""
    return readiness_probe(db=db)


# 🔴 Item 5: Protect /metrics in production
@app.get("/metrics")
def get_metrics(
    authorization: str = Header(None)
):
    """
    Prometheus telemetry endpoint.
    Requires Admin Bearer JWT token when in production mode.
    """
    if settings.ENV.lower() == "production":
        is_authenticated = False
        if authorization and authorization.startswith("Bearer "):
            token = authorization.split(" ")[1]
            try:
                verify_admin_token(token)
                is_authenticated = True
            except Exception as e:  # noqa: BLE001
                logger.debug(f"Metrics authentication failed: {e}")

        if not is_authenticated:
            raise HTTPException(status_code=403, detail="Access denied to /metrics in production. Admin service JWT token required.")

    return Response(content=metrics_collector.generate_prometheus_output(), media_type="text/plain; version=0.0.4")




@app.post("/auth/register", response_model=RegisterResponse, status_code=201)
@limiter.limit(settings.RATE_LIMIT_AUTH)
def register(request: Request, payload: RegisterRequest, db: Session = Depends(get_db)):
    """Create an account: password for sign-in plus a personal step-up PIN.

    Accounts created before sign-in existed have no password yet; the first
    registration for such a user ID claims it (recorded in the audit log).
    """
    client_ip = request.client.host if request.client else "127.0.0.1"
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
        ip_address=client_ip,
    )
    return RegisterResponse(status="created", user_id=payload.user_id)


@app.post(
    "/session/start",
    response_model=StartSessionResponse
)
@limiter.limit(settings.RATE_LIMIT_START)
def start_session(
    request: Request,
    payload: StartSessionRequest,
    db: Session = Depends(get_db)
):

    """Sign in with user ID + password and start a monitored session."""
    client_ip = request.client.host if request.client else "127.0.0.1"
    student = crud.get_student(db, payload.user_id)

    if student is None or not student.password_hash:
        burn_time(payload.password)  # same response time whether or not the user exists
        ok = False
    else:
        ok = verify_secret(payload.password, student.password_hash)

    if not ok:
        record_audit_event(
            db=db,
            actor=payload.user_id,
            action="login",
            target="session_start",
            result="FAILURE",
            details="Invalid user ID or password.",
            ip_address=client_ip,
        )
        metrics_collector.record_auth_failure()
        # One generic message: never reveal whether the user ID exists.
        raise HTTPException(status_code=401, detail="Invalid user ID or password")

    # Create a TrustGuard session
    session = create_session(
        payload.user_id,
        payload.demo_mode
    )

    # Create the matching DB-backed exam session so that
    # trust logs for this session can be tied back to it
    exam_session = crud.create_exam_session(db, student.id)
    set_exam_session_id(session["session_id"], exam_session.id)

    # Generate JWT access token with role
    role = "admin" if (payload.admin_pin and payload.admin_pin == ADMIN_PIN) else "user"
    access_token = create_access_token(data={"sub": payload.user_id, "session_id": session["session_id"], "role": role})

    record_audit_event(
        db=db,
        actor=payload.user_id,
        action="login",
        target=session["session_id"],
        result="SUCCESS",
        details=f"Session started (role={role}).",
        ip_address=client_ip,
    )

    return StartSessionResponse(
        session_id=session["session_id"],
        status=session["status"],
        message="Session started successfully",
        access_token=access_token,
        token_type="bearer"
    )


@app.post("/admin/login")
@limiter.limit(settings.RATE_LIMIT_AUTH)
def admin_login(request: Request, payload: AdminLoginRequest, db: Session = Depends(get_db)):
    """
    Admin authentication endpoint. Issues an admin-scoped JWT access token.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"

    if payload.admin_pin != ADMIN_PIN:
        record_audit_event(
            db=db,
            actor="unknown_admin_attempt",
            action="admin_login",
            target="system_admin",
            result="FAILURE",
            details="Invalid Admin Security PIN submitted.",
            ip_address=client_ip,
        )
        metrics_collector.record_auth_failure()
        raise HTTPException(status_code=403, detail="Invalid Admin Security PIN")

    access_token = create_access_token(data={"sub": "admin", "session_id": "admin_session", "role": "admin"})

    record_audit_event(
        db=db,
        actor="admin",
        action="admin_login",
        target="system_admin",
        result="SUCCESS",
        details="Admin authentication token generated successfully.",
        ip_address=client_ip,
    )

    return {"access_token": access_token, "token_type": "bearer", "role": "admin"}




def _process_biometric_evaluation(db: Session, student, request: FeatureRequest):
    similarity_score = 100.0
    features_dict = request.model_dump()
    has_signal = has_usable_biometric_signal(features_dict)
    explanations = []

    if not has_signal:
        return 0.0, 0.0, ["INSUFFICIENT_SIGNAL: Insufficient biometric timing captured during window."]

    if student:
        profile = crud.get_behavior_profile(db, student.id)
        if profile and profile.enrollment_status in ("BASELINE_READY", "AUTHENTICATING"):
            similarity_score, explanations = compare_with_profile(
                db,
                profile,
                features_dict=features_dict
            )

        else:
            explanations = ["Profile enrollment in progress — establishing behavioral baseline."]

        logger.debug(f"Similarity Score: {similarity_score}")
        trust_score = calculate_trust_score(features_dict, similarity_score)
    else:
        trust_score = calculate_trust_score(features_dict, 100.0)

    return trust_score, similarity_score, explanations



def _log_security_audit(db: Session, session_id: str, trust_score: float, similarity_score: float, request: FeatureRequest):
    crud.create_trust_log(
        db=db,
        session_id=session_id,
        trust_score=trust_score,
        decision_score=similarity_score,
        avg_dwell=request.avg_dwell_time_ms,
        avg_flight=request.avg_flight_time_ms,
        typing_speed=request.typing_speed_cps,
        avg_mouse_velocity=request.avg_mouse_velocity_px_s
    )

@app.post(
    "/session/features",
    response_model=FeatureResponse
)
def receive_features(
    request: FeatureRequest,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token)
):

    logger.debug("receive_features() called")
    
    # 1. Enforce JWT session_id = request session_id
    if request.session_id != token_payload.get("session_id"):
        raise HTTPException(
            status_code=403,
            detail="Session ID in JWT token does not match requested session ID"
        )

    session = get_session(request.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")

    # 2. Enforce JWT sub (user_id) = session user_id
    if session.get("user_id") != token_payload.get("sub"):
        raise HTTPException(
            status_code=403,
            detail="User ID in JWT token does not match session user ID"
        )

    current_state = session.get("security_state", "NORMAL")
    if current_state == "LOCKED":
        return FeatureResponse(
            status="locked",
            message="Workstation Locked: Continuous security policy violations detected.",
            trust_score=0.0,
            security_state="LOCKED"
        )

    if not add_features(request.session_id, request.model_dump()):
        raise HTTPException(status_code=404, detail="Invalid Session ID")

    session = get_session(request.session_id)

    if not has_usable_biometric_signal(request.model_dump()):
        last_score = session.get("last_trust_score", 50.0)
        return FeatureResponse(
            status="insufficient_data",
            message="INSUFFICIENT_SIGNAL: No usable biometric timing collected during window. Security state preserved.",
            trust_score=last_score,
            security_state=current_state,
            explanations=["Insufficient biometric data captured during window."]
        )



    session["last_trust_score"] = session.get("last_trust_score", 50.0)
    student = crud.get_student(db, session["user_id"])
    profile = crud.get_behavior_profile(db, student.id) if student else None

    # Handle NEW / ENROLLING profile lifecycle phase
    if student and (profile is None or profile.enrollment_status == "ENROLLING"):
        updated_profile = update_student_profile(
            db=db,
            student_id=student.id,
            avg_dwell_time=request.avg_dwell_time_ms,
            avg_flight_time=request.avg_flight_time_ms,
            typing_speed=request.typing_speed_cps,
            mouse_velocity=request.avg_mouse_velocity_px_s,
            is_enrollment_sample=True,
            features=request.model_dump(),
        )

        cnt = updated_profile.enrollment_count if updated_profile else 1
        status_str = updated_profile.enrollment_status if updated_profile else "ENROLLING"
        if status_str == "ENROLLING":
            save_session(request.session_id, session)
            return FeatureResponse(
                status="enrolling",
                message=f"Enrollment in progress (Sample {cnt}/5). Establishing behavioral baseline.",
                trust_score=100.0,
                security_state="NORMAL",
                explanations=[f"Enrollment phase active: {cnt}/5 trusted observation windows collected."]
            )

    adaptive_t = compute_adaptive_threshold(db, profile) if profile else 50.0

    trust_score, similarity_score, explanations = _process_biometric_evaluation(db, student, request)
    session["last_trust_score"] = trust_score
    metrics_collector.record_trust_score(trust_score)
    new_state = update_security_state(session, trust_score, adaptive_threshold=adaptive_t)

    # Attempt baseline adaptation (enforces high trust, high similarity, normal state, and observation count)
    if student:
        update_student_profile(
            db=db,
            student_id=student.id,
            avg_dwell_time=request.avg_dwell_time_ms,
            avg_flight_time=request.avg_flight_time_ms,
            typing_speed=request.typing_speed_cps,
            mouse_velocity=request.avg_mouse_velocity_px_s,
            trust_score=trust_score,
            similarity_score=similarity_score,
            security_state=new_state,
            high_trust_count=session.get("high_trust_count", 0),
            features=request.model_dump(),
        )

    step_up = is_step_up_required(session)
    save_session(request.session_id, session)

    _log_security_audit(db, session["exam_session_id"], trust_score, similarity_score, request)



    return FeatureResponse(
        status="locked" if new_state == "LOCKED" else ("warning" if step_up else "success"),
        message="Workstation Locked: Continuous security violations detected." if new_state == "LOCKED" else ("Step-Up Authentication Required." if step_up else "Features received successfully"),
        trust_score=trust_score,
        security_state=new_state,
        step_up_required=step_up,
        adaptive_threshold=adaptive_t,
        explanations=explanations,
        plausibility_score=global_plausibility(request.model_dump()),
    )



@app.post(
    "/student/register",
    response_model=StudentResponse
)
def register_student(
    request: StudentCreate,
    db: Session = Depends(get_db)
):
    student = crud.create_student(
        db,
        request.student_id,
        request.name,
        request.email
    )

    return StudentResponse(
        student_id=student.student_id,
        name=student.name,
        email=student.email,
        message="Student registered successfully"
    )


@app.get("/session/history")
@limiter.limit(settings.RATE_LIMIT_HISTORY)
def get_session_history(
    request: Request,
    x_admin_pin: str = Header(None),
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token)
):
    """
    Secure endpoint returning database session trust logs.
    Requires Bearer JWT with admin role AND header X-Admin-PIN.
    """
    if x_admin_pin != ADMIN_PIN:
        raise HTTPException(status_code=403, detail="Invalid Admin Security PIN")

    logs = crud.get_security_audit_logs(db, limit=50)
    
    result = []
    for log, student_id in logs:
        result.append({
            "timestamp": log.timestamp.isoformat() if log.timestamp else "",
            "student_id": student_id,
            "session_id": log.session_id,
            "trust_score": log.trust_score,
            "decision_score": log.decision_score,
            "avg_dwell": log.avg_dwell,
            "avg_flight": log.avg_flight,
            "typing_speed": log.typing_speed
        })
    return result



@app.post("/session/step-up/verify")
@limiter.limit(settings.RATE_LIMIT_AUTH)
def verify_step_up(
    request: Request,
    payload: StepUpVerifyRequest,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token)
):
    """
    Priority C: Step-Up Re-Authentication Endpoint.
    Requires valid JWT token matching the session_id and user_id, plus user PIN challenge.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"

    # 1. Enforce JWT session_id = request session_id
    if payload.session_id != token_payload.get("session_id"):
        record_audit_event(
            db=db,
            actor=token_payload.get("sub", "unknown"),
            action="step_up_failure",
            target=payload.session_id,
            result="FAILURE",
            details="Session ID mismatch between JWT and payload.",
            ip_address=client_ip,
        )
        metrics_collector.record_step_up_failure()
        raise HTTPException(status_code=403, detail="Session ID in JWT token does not match requested session ID")

    session = get_session(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")

    # 2. Enforce JWT sub (user_id) = session user_id
    if session.get("user_id") != token_payload.get("sub"):
        record_audit_event(
            db=db,
            actor=token_payload.get("sub", "unknown"),
            action="step_up_failure",
            target=payload.session_id,
            result="FAILURE",
            details="User ID mismatch between JWT and session.",
            ip_address=client_ip,
        )
        metrics_collector.record_step_up_failure()
        raise HTTPException(status_code=403, detail="User ID in JWT token does not match session user ID")

    if session.get("security_state") == "LOCKED":
        raise HTTPException(status_code=423, detail="Workstation is locked. An administrator must unlock it.")

    student = crud.get_student(db, session["user_id"])

    # 3. Verify the user: typing-signature phrase (behavioural) or personal PIN (fallback)
    def _fail(details: str, http_detail: str, status_code: int = 401):
        # Repeated wrong answers lock the workstation instead of allowing unlimited guessing.
        failures = session.get("step_up_failures", 0) + 1
        session["step_up_failures"] = failures
        if failures >= MAX_STEP_UP_FAILURES:
            session["security_state"] = "LOCKED"
            details += f" Locked after {failures} failed step-up attempts."
            http_detail = "Too many failed step-up attempts. Workstation locked; an administrator must unlock it."
            status_code = 423
        save_session(payload.session_id, session)
        record_audit_event(
            db=db,
            actor=token_payload.get("sub", "user"),
            action="step_up_failure",
            target=payload.session_id,
            result="FAILURE",
            details=details,
            ip_address=client_ip,
        )
        metrics_collector.record_step_up_failure()
        raise HTTPException(status_code=status_code, detail=http_detail)

    if payload.phrase_attempt is not None:
        row = crud.get_phrase_template(db, student.id) if student else None
        if row is None:
            raise HTTPException(status_code=409, detail="No typing signature enrolled for this user")
        try:
            x = phrase_vector([e.model_dump() for e in payload.phrase_attempt], row.phrase)
        except PhraseError as e:
            _fail(f"Invalid typing-signature attempt: {e}", f"Typing attempt rejected: {e}", 422)
        template = verifier.Template.from_dict(json.loads(row.template))
        score = verifier.similarity(template, x)
        if score < PHRASE_ACCEPT_THRESHOLD:
            _fail(
                f"Typing signature mismatch (similarity {score:.1f} < {PHRASE_ACCEPT_THRESHOLD:.0f}).",
                f"Typing signature did not match (similarity {score:.0f}/100)",
            )
        method = f"typing signature (similarity {score:.1f})"
    elif payload.pin is not None:
        if not verify_secret(payload.pin, student.pin_hash if student else None):
            _fail("Invalid step-up PIN.", "Invalid step-up PIN")
        method = "PIN"
    else:
        raise HTTPException(status_code=422, detail="Provide either phrase_attempt or pin")

    session["security_state"] = "NORMAL"
    session["low_trust_count"] = 0
    session["high_trust_count"] = 0
    session["step_up_completed"] = True
    session["step_up_failures"] = 0
    save_session(payload.session_id, session)

    record_audit_event(
        db=db,
        actor=token_payload.get("sub", "user"),
        action="step_up_success",
        target=payload.session_id,
        result="SUCCESS",
        details=f"Step-Up re-authentication succeeded via {method}. Workstation restored to NORMAL.",
        ip_address=client_ip,
    )

    logger.info(f"[SECURITY] Step-Up Re-Authentication succeeded for session {payload.session_id}")
    return {"status": "success", "message": "Step-Up verification successful. Workstation status restored to NORMAL.", "security_state": "NORMAL", "method": method}


# ---------------------------------------------------------------------------
# Typing-signature enrollment (fixed phrase, per-user verifier)
# ---------------------------------------------------------------------------
PHRASE_MIN_ATTEMPTS = 10
MAX_STEP_UP_FAILURES = 5
PHRASE_ACCEPT_THRESHOLD = 50.0


def _session_student(db: Session, session_id: str, token_payload: dict):
    if session_id != token_payload.get("session_id"):
        raise HTTPException(status_code=403, detail="Session ID in JWT token does not match requested session ID")
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")
    if session.get("user_id") != token_payload.get("sub"):
        raise HTTPException(status_code=403, detail="User ID in JWT token does not match session user ID")
    student = crud.get_student(db, session["user_id"])
    if student is None:
        raise HTTPException(status_code=404, detail="Unknown user")
    return session, student


@app.get("/biometrics/phrase/status", response_model=PhraseStatusResponse)
def phrase_status(
    session_id: str,
    db: Session = Depends(get_db),
    token_payload: dict = Depends(verify_session_token),
):
    _, student = _session_student(db, session_id, token_payload)
    row = crud.get_phrase_template(db, student.id)
    return PhraseStatusResponse(
        enrolled=row is not None,
        phrase=row.phrase if row else DEFAULT_PHRASE,
        n_samples=row.n_samples if row else 0,
        min_attempts=PHRASE_MIN_ATTEMPTS,
    )


@app.post("/biometrics/phrase/enroll", response_model=PhraseEnrollResponse)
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
    session, student = _session_student(db, payload.session_id, token_payload)
    existing = crud.get_phrase_template(db, student.id)
    if existing is not None:
        if not payload.replace:
            raise HTTPException(status_code=409, detail="Typing signature already enrolled (set replace=true to re-enroll)")
        if session.get("security_state", "NORMAL") != "NORMAL":
            raise HTTPException(status_code=403, detail="Re-enrollment is only allowed while the session is in NORMAL state")

    vectors, rejected = [], 0
    for attempt in payload.attempts:
        try:
            vectors.append(phrase_vector([e.model_dump() for e in attempt], DEFAULT_PHRASE))
        except PhraseError:
            rejected += 1
    if len(vectors) < PHRASE_MIN_ATTEMPTS:
        raise HTTPException(
            status_code=422,
            detail=f"Need at least {PHRASE_MIN_ATTEMPTS} valid attempts at '{DEFAULT_PHRASE}' (got {len(vectors)})",
        )

    template = verifier.fit(vectors, margin=verifier.PHRASE_MARGIN)
    crud.save_phrase_template(db, student.id, DEFAULT_PHRASE, template.to_dict(), len(vectors))
    record_audit_event(
        db=db,
        actor=student.student_id,
        action="phrase_enrolled",
        target=payload.session_id,
        result="SUCCESS",
        details=f"Typing signature enrolled from {len(vectors)} attempts ({rejected} rejected).",
        ip_address=request.client.host if request.client else "127.0.0.1",
    )
    return PhraseEnrollResponse(status="enrolled", phrase=DEFAULT_PHRASE, n_samples=len(vectors), rejected_attempts=rejected)


@app.post("/session/override/lock")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def override_lock(
    request: Request,
    payload: OverrideLockRequest,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token)
):
    """
    Priority C: Administrative Force Lock Intervention.
    Requires Admin JWT token and Admin PIN.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"
    admin_actor = admin_token.get("sub", "admin")

    if payload.admin_pin != ADMIN_PIN:
        record_audit_event(
            db=db,
            actor=admin_actor,
            action="admin_override",
            target=payload.session_id,
            result="FAILURE",
            details="Invalid Admin PIN during force lock attempt.",
            ip_address=client_ip,
        )
        raise HTTPException(status_code=403, detail="Invalid Admin PIN")

    session = get_session(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")

    session["security_state"] = "LOCKED"
    save_session(payload.session_id, session)

    record_audit_event(
        db=db,
        actor=admin_actor,
        action="session_lock",
        target=payload.session_id,
        result="SUCCESS",
        details="Session forcibly locked by administrator.",
        ip_address=client_ip,
    )
    metrics_collector.record_session_lock()
    metrics_collector.record_admin_override()

    logger.warning(f"[ADMIN OVERRIDE] Session {payload.session_id} forcibly LOCKED by administrator.")
    return {"status": "locked", "message": "Workstation forcibly locked by administrator.", "security_state": "LOCKED"}


@app.post("/session/override/unlock")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def override_unlock(
    request: Request,
    payload: OverrideUnlockRequest,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token)
):
    """
    Priority C: Administrative Emergency Unlock Override.
    Requires Admin JWT token and Admin PIN.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"
    admin_actor = admin_token.get("sub", "admin")

    if payload.admin_pin != ADMIN_PIN:
        record_audit_event(
            db=db,
            actor=admin_actor,
            action="admin_override",
            target=payload.session_id,
            result="FAILURE",
            details="Invalid Admin PIN during emergency unlock attempt.",
            ip_address=client_ip,
        )
        raise HTTPException(status_code=403, detail="Invalid Admin PIN")

    session = get_session(payload.session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Invalid Session ID")

    session["security_state"] = "NORMAL"
    session["low_trust_count"] = 0
    session["high_trust_count"] = 0
    session["step_up_completed"] = True
    save_session(payload.session_id, session)

    record_audit_event(
        db=db,
        actor=admin_actor,
        action="session_unlock",
        target=payload.session_id,
        result="SUCCESS",
        details="Session emergency unlock granted by administrator.",
        ip_address=client_ip,
    )
    metrics_collector.record_admin_override()

    logger.info(f"[ADMIN OVERRIDE] Session {payload.session_id} unlocked by administrator.")
    return {"status": "success", "message": "Workstation lock cleared by administrator.", "security_state": "NORMAL"}


@app.get("/session/export/csv")
@limiter.limit(settings.RATE_LIMIT_EXPORT)
def export_csv_report(
    request: Request,
    x_admin_pin: str = Header(None),
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token)
):
    """
    Priority C: Export Security Audit Logs as CSV Report.
    Requires Admin JWT token and Admin PIN.
    """
    client_ip = request.client.host if request.client else "127.0.0.1"
    admin_actor = admin_token.get("sub", "admin")

    if x_admin_pin != ADMIN_PIN:
        record_audit_event(
            db=db,
            actor=admin_actor,
            action="export_generated",
            target="audit_report.csv",
            result="FAILURE",
            details="Invalid Admin PIN during CSV export.",
            ip_address=client_ip,
        )
        raise HTTPException(status_code=403, detail="Invalid Admin Security PIN")

    logs = crud.get_security_audit_logs(db, limit=200)

    record_audit_event(
        db=db,
        actor=admin_actor,
        action="export_generated",
        target="audit_report.csv",
        result="SUCCESS",
        details=f"Exported {len(logs)} audit log records.",
        ip_address=client_ip,
    )
    
    csv_lines = ["Timestamp,Student_ID,Session_ID,Trust_Score,Decision_Score,Avg_Dwell_ms,Avg_Flight_ms,Typing_Speed_cps"]
    for log, student_id in logs:
        ts = log.timestamp.isoformat() if log.timestamp else ""
        csv_lines.append(f"{ts},{student_id},{log.session_id},{log.trust_score:.1f},{log.decision_score:.3f},{log.avg_dwell:.2f},{log.avg_flight:.2f},{log.typing_speed:.2f}")

    content = "\n".join(csv_lines)
    return Response(
        content=content,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="trustguard_audit_report.csv"'}
    )


@app.get("/admin/audit/verify")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def verify_audit_chain_integrity(
    request: Request,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token)
):
    """
    Cryptographic Audit Trail Integrity Check.
    Verifies SHA-256 hash chaining across all recorded security events.
    """
    return verify_audit_log_chain(db)


@app.post("/admin/retention/clean")
@limiter.limit(settings.RATE_LIMIT_ADMIN_OVERRIDE)
def trigger_data_retention_cleanup(
    request: Request,
    db: Session = Depends(get_db),
    admin_token: dict = Depends(verify_admin_token)
):
    """
    Data Retention & Privacy Cleanup Endpoint.
    Prunes expired biometric enrollment buffer samples and continuous trust logs.
    """
    return enforce_data_retention_policy(db)







from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")


@app.get("/")
def serve_root():
    capture_path = os.path.join(frontend_dir, "capture.html")
    if os.path.exists(capture_path):
        return FileResponse(capture_path)
    return {"project": settings.PROJECT_NAME, "version": settings.VERSION, "status": "Running"}

# Serve Frontend Web Application (capture.html, style.css, script.js, modules/*.js)
if os.path.exists(frontend_dir):
    app.mount("/app", StaticFiles(directory=frontend_dir, html=True), name="frontend")



