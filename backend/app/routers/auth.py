"""Authenticatie: wachtwoord + TOTP-2FA, sessiebeheer, 2FA-setup."""
from __future__ import annotations

import base64
import io

import segno
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..config import settings
from ..database import get_db
from ..models import User
from ..security import (
    consume_recovery_code, current_user, hash_password, new_recovery_codes, new_totp_secret,
    totp_uri, verify_password, verify_totp,
)
from ..serializers import user as ser_user

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    email: str
    password: str


class CodeIn(BaseModel):
    code: str


class PasswordIn(BaseModel):
    password: str


def _qr_data_uri(uri: str) -> str:
    buf = io.BytesIO()
    segno.make(uri, error="m").save(buf, kind="svg", scale=5, dark="#0f172a")
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode()


@router.post("/login")
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.execute(select(User).where(User.email == body.email.lower().strip())).scalar_one_or_none()
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Onjuiste inloggegevens")
    request.session.clear()
    if user.totp_enabled:
        request.session["pending_user_id"] = user.id
        return {"twofa_required": True}
    request.session["user_id"] = user.id
    return {"twofa_required": False, "user": ser_user(user)}


@router.post("/2fa/verify")
def verify_2fa(body: CodeIn, request: Request, db: Session = Depends(get_db)):
    uid = request.session.get("pending_user_id")
    if not uid:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Geen 2FA in behandeling")
    user = db.get(User, uid)
    ok = verify_totp(user.totp_secret, body.code) or consume_recovery_code(user, body.code)
    if not ok:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Ongeldige 2FA-code")
    db.commit()
    request.session.pop("pending_user_id", None)
    request.session["user_id"] = user.id
    return {"user": ser_user(user)}


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user)):
    return ser_user(user)


@router.post("/2fa/setup")
def setup_2fa(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Toon QR + secret zodat de gebruiker 2FA kan activeren."""
    if not user.totp_secret:
        user.totp_secret = new_totp_secret()
        db.commit()
    uri = totp_uri(user.totp_secret, user.email)
    return {"secret": user.totp_secret, "otpauth_uri": uri, "qr": _qr_data_uri(uri),
            "issuer": settings.totp_issuer, "already_enabled": user.totp_enabled}


@router.post("/2fa/enable")
def enable_2fa(body: CodeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not user.totp_secret or not verify_totp(user.totp_secret, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Code klopt niet; probeer opnieuw")
    plain, hashed = new_recovery_codes()
    user.recovery_codes = hashed
    user.totp_enabled = True
    audit.log(db, user, "2fa.enable", "app_user", user.id)
    db.commit()
    return {"enabled": True, "recovery_codes": plain}


@router.post("/2fa/disable")
def disable_2fa(body: PasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Wachtwoord onjuist")
    user.totp_enabled = False
    user.recovery_codes = None
    audit.log(db, user, "2fa.disable", "app_user", user.id)
    db.commit()
    return {"enabled": False}
