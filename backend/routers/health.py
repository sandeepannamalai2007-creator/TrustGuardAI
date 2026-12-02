"""Liveness, readiness and Prometheus metrics."""
import logging
from datetime import UTC, datetime

import redis
from auth import decode_access_token
from config import settings
from database import get_db
from fastapi import APIRouter, Depends, Header, HTTPException, Response
from metrics import metrics_collector
from session_manager import prune_expired_sessions
from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

_SAMPLE_WINDOW = {"avg_dwell_time_ms": 110.0, "std_dwell_time_ms": 25.0, "avg_flight_time_ms": 150.0,
                  "std_flight_time_ms": 60.0, "typing_speed_cps": 4.5, "pause_frequency": 3.0}


@router.get("/live")
def liveness_probe():
    """The process is up."""
    return {"status": "alive", "timestamp": datetime.now(UTC).isoformat()}


@router.get("/ready")
def readiness_probe(db: Session = Depends(get_db)):
    """Database reachable, model artifacts load and score, and (in production) Redis answers."""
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
        ml_ok = 0 <= predict_trust_score(_SAMPLE_WINDOW) <= 100
    except Exception as e:  # noqa: BLE001
        logger.error(f"ML model readiness dry-run scoring failed: {e}")

    redis_ok = True
    if settings.ENV.lower() == "production":
        try:
            redis.Redis.from_url(settings.get_redis_url(), socket_timeout=2).ping()
        except Exception as e:  # noqa: BLE001
            logger.error(f"Redis readiness ping check failed: {e}")
            redis_ok = False

    ready = db_ok and ml_ok and redis_ok
    payload = {
        "status": "ready" if ready else "unready",
        "database": "connected" if db_ok else "disconnected",
        "ml_model": "loaded" if ml_ok else "unloaded",
        "redis": "connected" if redis_ok else "disconnected",
        "timestamp": datetime.now(UTC).isoformat(),
    }
    if not ready:
        raise HTTPException(status_code=503, detail=payload)
    return payload


@router.get("/health")
def health(db: Session = Depends(get_db)):
    """Alias of /ready, kept for existing clients."""
    return readiness_probe(db=db)


@router.get("/metrics")
def get_metrics(authorization: str = Header(None)):
    """Prometheus metrics. In production an admin bearer token is required."""
    if settings.ENV.lower() == "production":
        authorized = False
        if authorization and authorization.startswith("Bearer "):
            try:
                authorized = decode_access_token(authorization.split(" ")[1]).get("role") == "admin"
            except Exception as e:  # noqa: BLE001
                logger.debug(f"Metrics authentication failed: {e}")
        if not authorized:
            raise HTTPException(status_code=403, detail="Access denied to /metrics in production. Admin service JWT token required.")
    return Response(content=metrics_collector.generate_prometheus_output(), media_type="text/plain; version=0.0.4")
