"""Authenticatie & autorisatie: Argon2id, TOTP-2FA, sessies, RBAC-scoping."""
from __future__ import annotations

import secrets

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .database import get_db
from .models import Account, AccountGroup, GebruikerBeveiliging, OrgUnit, Role, User, UserScope

_ph = PasswordHasher()


# ---- Wachtwoorden (Argon2id) --------------------------------------------- #
def hash_password(plain: str) -> str:
    return _ph.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, plain)
    except VerifyMismatchError:
        return False


_TEKENS = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # zonder 0/O, 1/l/I


def tijdelijk_wachtwoord() -> str:
    """16 tekens in vier groepen (bv. 'Kx7m-p2Qa-Rt9w-Hn3e'): goed voor te lezen en door te geven."""
    return "-".join("".join(secrets.choice(_TEKENS) for _ in range(4)) for _ in range(4))


def controleer_nieuw_wachtwoord(nieuw: str, email: str) -> str | None:
    """Foutmelding of None."""
    if len(nieuw) < settings.wachtwoord_min_lengte:
        return f"Kies een wachtwoord van minimaal {settings.wachtwoord_min_lengte} tekens"
    if nieuw.strip().lower() == email.strip().lower():
        return "Je wachtwoord mag niet gelijk zijn aan je e-mailadres"
    return None


# ---- TOTP 2FA ------------------------------------------------------------- #
def new_totp_secret() -> str:
    return pyotp.random_base32()


def totp_uri(secret: str, email: str) -> str:
    return pyotp.totp.TOTP(secret).provisioning_uri(name=email, issuer_name=settings.totp_issuer)


def verify_totp(secret: str, code: str) -> bool:
    if not secret or not code:
        return False
    return pyotp.TOTP(secret).verify(code.strip().replace(" ", ""), valid_window=1)


# ---- Recovery codes ------------------------------------------------------- #
def new_recovery_codes(n: int = 10) -> tuple[list[str], list[str]]:
    """Retourneert (plaintext codes voor eenmalige weergave, gehashte codes voor opslag)."""
    plain = ["-".join(secrets.token_hex(2) for _ in range(2)) for _ in range(n)]
    return plain, [hash_password(c) for c in plain]


def consume_recovery_code(user: User, code: str) -> bool:
    if not user.recovery_codes:
        return False
    for i, h in enumerate(user.recovery_codes):
        if verify_password(code.strip(), h):
            remaining = list(user.recovery_codes)
            remaining.pop(i)
            user.recovery_codes = remaining
            return True
    return False


# ---- Beveiligingsstatus (Klepsy-eigen tabel naast app_user) -------------- #
TWEE_FACTOR_ROLLEN = (Role.CONTROLLER, Role.BEHEERDER)


def beveiliging(db: Session, user: User) -> GebruikerBeveiliging:
    """De beveiligingsregel van de gebruiker; maakt hem (nog niet gecommit) aan als hij ontbreekt."""
    b = db.get(GebruikerBeveiliging, user.id)
    if b is None:
        b = GebruikerBeveiliging(user_id=user.id, moet_wachtwoord_wijzigen=False, sessie_versie=0)
        db.add(b)
    return b


def moet_2fa_instellen(user: User) -> bool:
    return settings.twee_factor_verplicht and user.role in TWEE_FACTOR_ROLLEN and not user.totp_enabled


def trek_sessies_in(db: Session, user: User) -> None:
    """Alle bestaande sessies van deze gebruiker worden ongeldig (na reset of deactivatie)."""
    b = beveiliging(db, user)
    b.sessie_versie = (b.sessie_versie or 0) + 1


def start_sessie(request: Request, db: Session, user: User) -> None:
    request.session.clear()
    request.session["user_id"] = user.id
    request.session["versie"] = beveiliging(db, user).sessie_versie or 0


# ---- Sessie / current user ----------------------------------------------- #
def current_user_basis(request: Request, db: Session = Depends(get_db)) -> User:
    """Ingelogd en actief, met een geldige sessieversie. Zonder de verplichtingen hieronder:
    alleen voor /auth/me, wachtwoord wijzigen en 2FA instellen."""
    uid = request.session.get("user_id")
    if not uid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Niet ingelogd")
    user = db.get(User, uid)
    if not user or not user.is_active:
        request.session.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sessie ongeldig")
    if request.session.get("versie", 0) != (beveiliging(db, user).sessie_versie or 0):
        request.session.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Je sessie is beëindigd; log opnieuw in")
    return user


def moet_wachtwoord_wijzigen(db: Session, user: User) -> bool:
    return settings.wachtwoord_wijzigen_verplicht and beveiliging(db, user).moet_wachtwoord_wijzigen


def current_user(request: Request, user: User = Depends(current_user_basis), db: Session = Depends(get_db)) -> User:
    """Ingelogd én aan de verplichtingen voldaan: tijdelijk wachtwoord gewijzigd en (voor controller
    en beheerder) tweestapsverificatie ingesteld. Server-side afgedwongen op elk endpoint."""
    if moet_wachtwoord_wijzigen(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"code": "WACHTWOORD_WIJZIGEN",
                                                        "melding": "Wijzig eerst je tijdelijke wachtwoord"})
    if moet_2fa_instellen(user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, {"code": "TWEE_FACTOR_INSTELLEN",
                                                        "melding": "Stel eerst tweestapsverificatie in"})
    return user


def require_roles(*roles: Role):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles and user.role != Role.BEHEERDER:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Onvoldoende rechten voor deze actie")
        return user
    return dep


# ---- Scoping: org-subtree + rekeningschema-tak --------------------------- #
def _descendant_org_ids(db: Session, root_id: int) -> set[int]:
    ids = {root_id}
    frontier = [root_id]
    while frontier:
        rows = db.execute(select(OrgUnit.id).where(OrgUnit.parent_id.in_(frontier))).scalars().all()
        new = [r for r in rows if r not in ids]
        ids.update(new)
        frontier = new
    return ids


def _descendant_group_ids(db: Session, root_id: int) -> set[int]:
    ids = {root_id}
    frontier = [root_id]
    while frontier:
        rows = db.execute(select(AccountGroup.id).where(AccountGroup.parent_id.in_(frontier))).scalars().all()
        new = [r for r in rows if r not in ids]
        ids.update(new)
        frontier = new
    return ids


def accessible_org_ids(db: Session, user: User) -> set[int] | None:
    """None = geen beperking (ziet alles). Anders de toegestane org-eenheid-ids."""
    if user.role in (Role.BESTUURDER, Role.BEHEERDER, Role.ADMINISTRATEUR, Role.CONTROLLER, Role.TOEZICHTHOUDER):
        return None
    scopes = [s for s in user.scopes if s.org_unit_id]
    if not scopes:
        return None
    allowed: set[int] = set()
    for s in scopes:
        allowed |= _descendant_org_ids(db, s.org_unit_id)
    return allowed


def user_can_write_org(db: Session, user: User, org_unit_id: int) -> bool:
    if user.role == Role.TOEZICHTHOUDER:
        return False  # alleen-lezen
    if user.role in (Role.BEHEERDER, Role.ADMINISTRATEUR, Role.CONTROLLER):
        return True
    write_scopes = [s for s in user.scopes if s.org_unit_id and s.can_write]
    if not write_scopes:
        return user.role in (Role.DIRECTEUR, Role.HR)  # geen scope ingesteld -> rol bepaalt
    for s in write_scopes:
        if org_unit_id in _descendant_org_ids(db, s.org_unit_id):
            return True
    return False


def user_can_use_account(db: Session, user: User, account_id: int) -> bool:
    """Rechten op delen van het rekeningschema."""
    if user.role in (Role.BEHEERDER, Role.ADMINISTRATEUR, Role.BESTUURDER, Role.CONTROLLER, Role.TOEZICHTHOUDER):
        return True
    acc_scopes = [s for s in user.scopes if s.account_group_id]
    if not acc_scopes:
        return True  # geen beperking ingesteld
    acc = db.get(Account, account_id)
    if not acc or acc.group_id is None:
        return True
    allowed_groups: set[int] = set()
    for s in acc_scopes:
        allowed_groups |= _descendant_group_ids(db, s.account_group_id)
    return acc.group_id in allowed_groups
