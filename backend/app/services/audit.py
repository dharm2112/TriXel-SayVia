from uuid import UUID

from sqlalchemy.orm import Session

from app.models import AuditEvent


def record_audit_event(
    db: Session,
    action: str,
    outcome: str,
    *,
    hospital_id: UUID | None = None,
    actor_user_id: UUID | None = None,
    target_type: str | None = None,
    target_id: UUID | None = None,
    reason_code: str | None = None,
    details: dict[str, str] | None = None,
    commit: bool = True,
) -> AuditEvent:
    event = AuditEvent(
        hospital_id=hospital_id,
        actor_user_id=actor_user_id,
        action=action,
        outcome=outcome,
        target_type=target_type,
        target_id=target_id,
        reason_code=reason_code,
        details=details,
    )
    db.add(event)
    if commit:
        db.commit()
    else:
        db.flush()
    return event
