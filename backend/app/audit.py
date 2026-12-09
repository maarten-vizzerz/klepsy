"""Audittrail: alle mutaties via de API worden gelogd in `audit_log` (ONTWERP §9)."""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .models import AuditLog, User


def log(db: Session, user: User | None, action: str, entity_type: str | None = None,
        entity_id: int | None = None, detail: dict[str, Any] | None = None,
        organization_id: int | None = None) -> AuditLog:
    """Voeg een auditregel toe aan de sessie (commit gebeurt door de aanroeper, in dezelfde
    transactie als de mutatie zelf)."""
    org_id = organization_id if organization_id is not None else (user.organization_id if user else None)
    if org_id is None:
        raise ValueError("audit.log: organization_id onbekend")
    entry = AuditLog(organization_id=org_id, user_id=user.id if user else None, action=action,
                     entity_type=entity_type, entity_id=entity_id, detail=detail)
    db.add(entry)
    return entry
