"""Write and read the administrator change log."""

import json
import logging
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.change_log import ChangeLog
from app.models.user import User

logger = logging.getLogger("app.change_log")


def record(
    session: Session,
    *,
    actor: User,
    action: str,
    target_type: str,
    target_id: uuid.UUID,
    **details: object,
) -> ChangeLog:
    """Note what an administrator did. Committed by the caller's transaction."""
    entry = ChangeLog(
        actor_id=actor.id,
        actor_email=actor.email,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=json.dumps(details, default=str, sort_keys=True),
    )
    session.add(entry)
    session.flush()
    logger.info(
        "admin_action action=%s target_type=%s target_id=%s actor=%s",
        action,
        target_type,
        target_id,
        actor.email,
    )
    return entry


def for_target(session: Session, *, target_type: str, target_id: uuid.UUID) -> list[ChangeLog]:
    statement = (
        select(ChangeLog)
        .where(ChangeLog.target_type == target_type, ChangeLog.target_id == target_id)
        .order_by(ChangeLog.created_at)
    )
    return list(session.scalars(statement))
