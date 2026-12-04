from datetime import UTC, datetime, timedelta

from db_models import EnrollmentBuffer, TrustLog
from logging_config import log_security_event
from policy import get_policy
from sqlalchemy.orm import Session


def enforce_data_retention_policy(db: Session) -> dict:
    """
    Automated data retention and privacy cleanup service.
    Prunes expired raw biometric enrollment buffers and granular trust logs.
    """
    now = datetime.now(UTC).replace(tzinfo=None)  # columns are naive UTC
    pol = get_policy(db)  # retention periods are part of the admin-editable policy

    # 1. Prune raw biometric enrollment telemetry older than the policy allows
    enrollment_cutoff = now - timedelta(days=pol.enrollment_retention_days)
    deleted_buffers = (
        db.query(EnrollmentBuffer)
        .filter(EnrollmentBuffer.created_at < enrollment_cutoff)
        .delete(synchronize_session=False)
    )

    # 2. Prune granular trust logs older than the policy allows
    trust_logs_cutoff = now - timedelta(days=pol.trust_log_retention_days)
    deleted_logs = (
        db.query(TrustLog)
        .filter(TrustLog.timestamp < trust_logs_cutoff)
        .delete(synchronize_session=False)
    )

    db.commit()

    result = {
        "status": "success",
        "deleted_enrollment_buffers": deleted_buffers,
        "deleted_trust_logs": deleted_logs,
        "enrollment_retention_days": pol.enrollment_retention_days,
        "trust_logs_retention_days": pol.trust_log_retention_days,
    }

    log_security_event(
        event="data_retention_cleanup",
        actor="system",
        result="SUCCESS",
        deleted_buffers=deleted_buffers,
        deleted_logs=deleted_logs,
    )

    return result
