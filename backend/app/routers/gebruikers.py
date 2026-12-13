"""Gebruikersbeheer (alleen de rol BEHEERDER): aanmaken met rol en scope, wijzigen, deactiveren
in plaats van verwijderen (de audittrail blijft kloppen), wachtwoord en 2FA resetten.

Tijdelijke wachtwoorden worden eenmalig in het antwoord getoond en nooit gelogd; de beheerder
geeft ze zelf door zolang er geen mailprovider is gekoppeld. Bij de eerste keer inloggen moet de
gebruiker het wachtwoord wijzigen. Elke mutatie komt in audit_log."""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import audit
from ..database import get_db
from ..enums import Role
from ..models import AccountGroup, GebruikerBeveiliging, OrgUnit, User, UserScope
from ..security import (
    TWEE_FACTOR_ROLLEN, beveiliging, hash_password, moet_2fa_instellen, require_roles, tijdelijk_wachtwoord,
    trek_sessies_in,
)

router = APIRouter(prefix="/api/gebruikers", tags=["gebruikers"])
BEHEER = require_roles()          # zonder rollen: alleen BEHEERDER (die mag altijd)


class ScopeIn(BaseModel):
    org_unit_id: int | None = None
    account_group_id: int | None = None
    can_write: bool = False


class GebruikerIn(BaseModel):
    naam: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: Role
    scopes: list[ScopeIn] = Field(default_factory=list, max_length=100)


def _ser(db: Session, u: User) -> dict:
    b = db.get(GebruikerBeveiliging, u.id)
    return {
        "id": u.id, "naam": u.naam, "email": u.email, "role": u.role.value, "is_active": u.is_active,
        "totp_enabled": u.totp_enabled, "moet_2fa_instellen": moet_2fa_instellen(u),
        "twee_factor_verplicht": u.role in TWEE_FACTOR_ROLLEN,
        "herstelcodes_over": len(u.recovery_codes or []) if u.totp_enabled else None,
        "moet_wachtwoord_wijzigen": bool(b and b.moet_wachtwoord_wijzigen),
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "gedeactiveerd_op": b.gedeactiveerd_op.isoformat() if b and b.gedeactiveerd_op else None,
        "scopes": [{"org_unit_id": s.org_unit_id, "account_group_id": s.account_group_id, "can_write": s.can_write}
                   for s in u.scopes],
    }


def _eigen(db: Session, uid: int, beheerder: User) -> User:
    u = db.get(User, uid)
    if not u or u.organization_id != beheerder.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Gebruiker niet gevonden")
    return u


def _scopes(db: Session, org_id: int, scopes: list[ScopeIn]) -> list[UserScope]:
    uit = []
    for s in scopes:
        if (s.org_unit_id is None) == (s.account_group_id is None):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                                "Een scope is óf een org-eenheid óf een tak van het rekeningschema")
        obj = db.get(OrgUnit, s.org_unit_id) if s.org_unit_id else db.get(AccountGroup, s.account_group_id)
        if not obj or obj.organization_id != org_id:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Onbekende org-eenheid of verdichting in de scope")
        uit.append(UserScope(org_unit_id=s.org_unit_id, account_group_id=s.account_group_id, can_write=s.can_write))
    return uit


def _actieve_beheerders(db: Session, org_id: int) -> int:
    return db.execute(select(func.count()).select_from(User).where(
        User.organization_id == org_id, User.role == Role.BEHEERDER, User.is_active.is_(True))).scalar()


def _email_vrij(db: Session, email: str, behalve: int | None = None) -> None:
    q = select(User.id).where(func.lower(User.email) == email)
    if behalve:
        q = q.where(User.id != behalve)
    if db.execute(q).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Dit e-mailadres is al in gebruik")


def _detail(body: GebruikerIn) -> dict:
    return body.model_dump(mode="json")


@router.get("")
def lijst(user: User = Depends(BEHEER), db: Session = Depends(get_db)):
    rows = db.execute(select(User).where(User.organization_id == user.organization_id)
                      .order_by(User.is_active.desc(), User.naam)).scalars()
    return [_ser(db, u) for u in rows]


@router.post("")
def maak(body: GebruikerIn, user: User = Depends(BEHEER), db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    _email_vrij(db, email)
    wachtwoord = tijdelijk_wachtwoord()
    u = User(organization_id=user.organization_id, naam=body.naam.strip(), email=email, role=body.role,
             password_hash=hash_password(wachtwoord), is_active=True)
    u.scopes = _scopes(db, user.organization_id, body.scopes)
    db.add(u)
    db.flush()
    db.add(GebruikerBeveiliging(user_id=u.id, moet_wachtwoord_wijzigen=True, sessie_versie=0))
    audit.log(db, user, "gebruiker.create", "app_user", u.id, _detail(body))
    db.commit()
    return {"gebruiker": _ser(db, u), "tijdelijk_wachtwoord": wachtwoord}


@router.put("/{uid}")
def wijzig(uid: int, body: GebruikerIn, user: User = Depends(BEHEER), db: Session = Depends(get_db)):
    u = _eigen(db, uid, user)
    email = body.email.strip().lower()
    _email_vrij(db, email, behalve=u.id)
    if u.role == Role.BEHEERDER and body.role != Role.BEHEERDER and u.is_active \
            and _actieve_beheerders(db, user.organization_id) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Er moet minstens één actieve beheerder blijven")
    voor = _ser(db, u)
    u.naam, u.email, u.role = body.naam.strip(), email, body.role
    u.scopes = _scopes(db, user.organization_id, body.scopes)
    # rol of rechten gewijzigd: lopende sessies van die gebruiker beëindigen (niet de eigen)
    rechten_anders = voor["role"] != body.role.value or voor["scopes"] != [s.model_dump() for s in body.scopes]
    if rechten_anders and u.id != user.id:
        trek_sessies_in(db, u)
    audit.log(db, user, "gebruiker.update", "app_user", u.id,
              {"voor": {k: voor[k] for k in ("naam", "email", "role", "scopes")}, "na": _detail(body)})
    db.commit()
    return _ser(db, u)


@router.post("/{uid}/deactiveer")
def deactiveer(uid: int, user: User = Depends(BEHEER), db: Session = Depends(get_db)):
    u = _eigen(db, uid, user)
    if u.id == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Je kunt jezelf niet deactiveren")
    if not u.is_active:
        return _ser(db, u)
    if u.role == Role.BEHEERDER and _actieve_beheerders(db, user.organization_id) <= 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "Er moet minstens één actieve beheerder blijven")
    u.is_active = False
    b = beveiliging(db, u)
    b.gedeactiveerd_op, b.gedeactiveerd_door_id = datetime.now(timezone.utc), user.id
    trek_sessies_in(db, u)
    audit.log(db, user, "gebruiker.deactiveer", "app_user", u.id, {"email": u.email})
    db.commit()
    return _ser(db, u)


@router.post("/{uid}/activeer")
def activeer(uid: int, user: User = Depends(BEHEER), db: Session = Depends(get_db)):
    u = _eigen(db, uid, user)
    if u.is_active:
        return _ser(db, u)
    u.is_active = True
    b = beveiliging(db, u)
    b.gedeactiveerd_op = b.gedeactiveerd_door_id = None
    audit.log(db, user, "gebruiker.activeer", "app_user", u.id, {"email": u.email})
    db.commit()
    return _ser(db, u)


@router.post("/{uid}/wachtwoord-reset")
def wachtwoord_reset(uid: int, user: User = Depends(BEHEER), db: Session = Depends(get_db)):
    """Nieuw tijdelijk wachtwoord (eenmalig getoond); de gebruiker moet het bij de eerste keer
    inloggen wijzigen. Lopende sessies van die gebruiker worden beëindigd."""
    u = _eigen(db, uid, user)
    if u.id == user.id:
        raise HTTPException(status.HTTP_409_CONFLICT, "Wijzig je eigen wachtwoord via Beveiliging")
    wachtwoord = tijdelijk_wachtwoord()
    u.password_hash = hash_password(wachtwoord)
    beveiliging(db, u).moet_wachtwoord_wijzigen = True
    trek_sessies_in(db, u)
    audit.log(db, user, "gebruiker.wachtwoord_reset", "app_user", u.id, {"email": u.email})
    db.commit()
    return {"gebruiker": _ser(db, u), "tijdelijk_wachtwoord": wachtwoord}


@router.post("/{uid}/2fa-reset")
def twee_factor_reset(uid: int, user: User = Depends(BEHEER), db: Session = Depends(get_db)):
    """Voor wie telefoon én herstelcodes kwijt is: 2FA loskoppelen. Is 2FA verplicht voor de rol,
    dan moet de gebruiker het bij de volgende keer inloggen opnieuw instellen. Ook op jezelf
    toegestaan (nieuwe telefoon), dan eindigt ook je eigen sessie."""
    u = _eigen(db, uid, user)
    u.totp_enabled = False
    u.totp_secret = None
    u.recovery_codes = None
    trek_sessies_in(db, u)
    audit.log(db, user, "gebruiker.2fa_reset", "app_user", u.id, {"email": u.email})
    db.commit()
    return _ser(db, u)
