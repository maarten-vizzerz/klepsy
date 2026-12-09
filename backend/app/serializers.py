"""Kleine serialisatie-helpers: ORM -> dict (zoals Futuro)."""
from __future__ import annotations

from decimal import Decimal

from .models import User


def d(x) -> float | None:
    """Alleen voor presentatie (JSON): rekenen gebeurt altijd met Decimal."""
    if x is None:
        return None
    return float(x) if isinstance(x, Decimal) else x


def user(u: User) -> dict:
    return {
        "id": u.id, "email": u.email, "naam": u.naam, "role": u.role.value,
        "is_active": u.is_active, "totp_enabled": u.totp_enabled,
    }
