"""Authenticatie: wachtwoord + TOTP-2FA, sessiebeheer, wachtwoord wijzigen, 2FA instellen.

Verplichtingen (server-side, zie security.current_user): een tijdelijk wachtwoord moet eerst
gewijzigd worden; controller en beheerder moeten 2FA instellen. Tot die tijd werken alleen
/me, /wachtwoord en de 2FA-instelendpoints (security.current_user_basis)."""
from __future__ import annotations

import base64
import io
from datetime import datetime, timezone

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import settings
from ..database import get_db
from ..models import User
from ..security import (
    TWEE_FACTOR_ROLLEN, beveiliging, consume_recovery_code, controleer_nieuw_wachtwoord, current_user,
    current_user_basis, hash_password, moet_2fa_instellen, moet_wachtwoord_wijzigen, new_recovery_codes, new_totp_secret, start_sessie,
    totp_uri, trek_sessies_in, verify_password, verify_totp,
)
from ..serializers import user as ser_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=500)


class CodeIn(BaseModel):
    code: str = Field(max_length=40)


class PasswordIn(BaseModel):
    password: str = Field(max_length=500)


class WachtwoordIn(BaseModel):
    huidig: str = Field(max_length=500)
    nieuw: str = Field(max_length=500)


def _qr_data_uri(uri: str) -> str:
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=5, dark="#0f172a")
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()


def _me(db: Session, user: User) -> dict:
    return {**ser_user(user), "moet_wachtwoord_wijzigen": moet_wachtwoord_wijzigen(db, user),
            "moet_2fa_instellen": moet_2fa_instellen(user),
            "twee_factor_verplicht": settings.twee_factor_verplicht and user.role in TWEE_FACTOR_ROLLEN}


def _ingelogd(request: Request, db: Session, user: User, via: str) -> dict:
    start_sessie(request, db, user)
    user.last_login_at = datetime.now(timezone.utc)
    audit.log(db, user, "auth.login", "app_user", user.id, {"via": via})
    db.commit()
    return _me(db, user)


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(User.email == body.email.lower().strip())).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        if user:
            audit.log(db, None, "auth.login_mislukt", "app_user", user.id, organization_id=user.organization_id)
            db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Onjuiste inloggegevens")
    request.session.clear()
    if user.totp_enabled:
        request.session["pending_user_id"] = user.id
        return {"twofa_required": True}
    return {"twofa_required": False, "user": _ingelogd(request, db, user, "wachtwoord")}


@router.post("/2fa/verify")
def verify_2fa(body: CodeIn, request: Request, db: Session = Depends(get_db)):
    uid = request.session.get("pending_user_id")
    if not uid:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen 2FA in behandeling")
    user = db.get(User, uid)
    if not user or not user.is_active or not user.totp_enabled:
        request.session.clear()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Log opnieuw in")
    if verify_totp(user.totp_secret, body.code):
        via = "2fa"
    elif consume_recovery_code(user, body.code):
        via = "herstelcode"
        audit.log(db, user, "2fa.herstelcode_gebruikt", "app_user", user.id,
                  {"resterend": len(user.recovery_codes or [])})
    else:
        audit.log(db, user, "auth.2fa_mislukt", "app_user", user.id)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Ongeldige code")
    return {"user": _ingelogd(request, db, user, via)}


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user_basis), db: Session = Depends(get_db)):
    return _me(db, user)


@router.post("/wachtwoord")
def wachtwoord_wijzigen(body: WachtwoordIn, request: Request, user: User = Depends(current_user_basis),
                        db: Session = Depends(get_db)):
    """Eigen wachtwoord wijzigen (ook verplicht na een tijdelijk wachtwoord). Andere sessies
    van deze gebruiker worden beëindigd; de huidige blijft geldig."""
    if not verify_password(body.huidig, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Huidig wachtwoord onjuist")
    if fout := controleer_nieuw_wachtwoord(body.nieuw, user.email):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, fout)
    if verify_password(body.nieuw, user.password_hash):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Kies een ander wachtwoord dan het huidige")
    user.password_hash = hash_password(body.nieuw)
    b = beveiliging(db, user)
    was_tijdelijk = b.moet_wachtwoord_wijzigen
    b.moet_wachtwoord_wijzigen = False
    b.wachtwoord_gewijzigd_op = datetime.now(timezone.utc)
    trek_sessies_in(db, user)
    db.flush()
    request.session["versie"] = b.sessie_versie
    audit.log(db, user, "auth.wachtwoord_gewijzigd", "app_user", user.id, {"was_tijdelijk": was_tijdelijk})
    db.commit()
    return _me(db, user)


@router.post("/2fa/setup")
def setup_2fa(user: User = Depends(current_user_basis), db: Session = Depends(get_db)):
    """QR + secret om 2FA te activeren. Een nieuw secret zolang 2FA nog niet actief is."""
    if user.totp_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tweestapsverificatie is al actief")
    if not user.totp_secret:
        user.totp_secret = new_totp_secret()
        db.commit()
    uri = totp_uri(user.totp_secret, user.email)
    return {"secret": user.totp_secret, "otpauth_uri": uri, "qr": _qr_data_uri(uri), "issuer": settings.totp_issuer}


@router.post("/2fa/enable")
def enable_2fa(body: CodeIn, user: User = Depends(current_user_basis), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tweestapsverificatie is al actief")
    if not user.totp_secret or not verify_totp(user.totp_secret, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Code klopt niet; probeer opnieuw")
    plain, hashed = new_recovery_codes()
    user.recovery_codes = hashed
    user.totp_enabled = True
    audit.log(db, user, "2fa.enable", "app_user", user.id)
    db.commit()
    return {"enabled": True, "recovery_codes": plain, "user": _me(db, user)}


@router.post("/2fa/herstelcodes")
def nieuwe_herstelcodes(body: CodeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Nieuwe set herstelcodes (de oude vervallen); bevestigen met een code uit de app."""
    if not user.totp_enabled or not verify_totp(user.totp_secret, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Code klopt niet")
    plain, hashed = new_recovery_codes()
    user.recovery_codes = hashed
    audit.log(db, user, "2fa.herstelcodes_vernieuwd", "app_user", user.id)
    db.commit()
    return {"recovery_codes": plain}


@router.post("/2fa/disable")
def disable_2fa(body: PasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if settings.twee_factor_verplicht and user.role in TWEE_FACTOR_ROLLEN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Voor jouw rol is tweestapsverificatie verplicht")
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wachtwoord onjuist")
    user.totp_enabled = False
    user.totp_secret = None
    user.recovery_codes = None
    audit.log(db, user, "2fa.disable", "app_user", user.id)
    db.commit()
    return {"enabled": False, "user": _me(db, user)}
