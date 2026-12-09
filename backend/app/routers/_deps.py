"""Gedeelde router-helpers: rollen en organisatie-afbakening."""
from __future__ import annotations

from fastapi import HTTPException, status

from ..enums import Role
from ..security import require_roles

# Inrichten en berekenen (ONTWERP §7); BEHEERDER mag altijd (zie security.require_roles)
INRICHTEN = require_roles(Role.CONTROLLER, Role.ADMINISTRATEUR)
DEFINITIEF_MAKEN = require_roles(Role.BESTUURDER, Role.CONTROLLER)


def niet_gevonden(wat: str = "Niet gevonden"):
    raise HTTPException(status.HTTP_404_NOT_FOUND, wat)


def eigen(obj, user, wat: str = "Niet gevonden"):
    """404 als het object niet bestaat of niet van de organisatie van de gebruiker is."""
    if obj is None or getattr(obj, "organization_id", user.organization_id) != user.organization_id:
        niet_gevonden(wat)
    return obj
