"""Append-only audit trail."""
from __future__ import annotations

import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog

log = logging.getLogger("audit")


async def audit(
    db: AsyncSession,
    *,
    action: str,
    actor_type: str,
    actor_id: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    outcome: str = "success",
    ip: str | None = None,
    details: dict[str, Any] | None = None,
    commit: bool = True,
) -> AuditLog:
    entry = AuditLog(
        action=action,
        actor_type=actor_type,
        actor_id=actor_id,
        target_type=target_type,
        target_id=target_id,
        outcome=outcome,
        ip=ip,
        details=details or {},
    )
    db.add(entry)
    if commit:
        await db.commit()
    log.info(
        "audit",
        extra={"action": action, "actor": f"{actor_type}:{actor_id}", "target": f"{target_type}:{target_id}", "outcome": outcome},
    )
    return entry
