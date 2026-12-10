"""Koppelingen met boekhoudpakketten (fase 4): AFAS Profit. Het token is alleen te schrijven,
nooit te lezen: de API meldt uitsluitend óf er een token is ingesteld."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..database import get_db
from ..enums import AfasOmgeving, KoppelingSoort
from ..importers import afas as af
from ..koppelingen import afas_sync
from ..koppelingen.afas_client import AfasFout, controleer_naam, controleer_omgeving
from ..koppelingen.geheim import versleutel
from ..models import Koppeling, User
from ..security import current_user
from ._deps import INRICHTEN, eigen

router = APIRouter(prefix="/api/koppelingen", tags=["koppelingen"])


class KoppelingIn(BaseModel):
    naam: str = Field(min_length=1, max_length=200)
    omgeving_id: str
    omgevingstype: AfasOmgeving = AfasOmgeving.PRODUCTIE
    token: str | None = Field(None, max_length=4000)   # leeg = ongewijzigd
    token_wissen: bool = False
    instellingen: dict | None = None
    actief: bool = True


def _ser(k: Koppeling) -> dict:
    return {"id": k.id, "soort": k.soort.value, "naam": k.naam, "omgeving_id": k.omgeving_id,
            "omgevingstype": k.omgevingstype.value, "token_ingesteld": bool(k.token_versleuteld),
            "instellingen": afas_sync.instellingen(k), "actief": k.actief,
            "laatste_sync_op": k.laatste_sync_op.isoformat() if k.laatste_sync_op else None,
            "laatste_sync_status": k.laatste_sync_status}


def _controleer(body: KoppelingIn) -> None:
    try:
        controleer_omgeving(body.omgeving_id)
        inst = body.instellingen or {}
        onbekend = set(inst) - set(afas_sync.STANDAARD_INSTELLINGEN)
        if onbekend:
            raise AfasFout(f"Onbekende instelling(en): {', '.join(sorted(onbekend))}")
        stromen = [inst.get("grootboek") or {}] + list(inst.get("open_posten") or [])
        for cfg in stromen:
            if cfg.get("connector"):
                controleer_naam(cfg["connector"])
            for v in (cfg.get("velden") or {}).values():
                if v:
                    controleer_naam(v, "veld-id")
        for cfg in inst.get("open_posten") or []:
            if cfg.get("soort") not in ("DEBITEUR", "CREDITEUR"):
                raise AfasFout("soort van een open-postenconnector is DEBITEUR of CREDITEUR")
        if inst.get("vanaf"):
            from datetime import date
            date.fromisoformat(inst["vanaf"])
    except (AfasFout, ValueError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))


def _pas_toe(k: Koppeling, body: KoppelingIn) -> None:
    k.naam, k.omgeving_id, k.omgevingstype, k.actief = body.naam, body.omgeving_id, body.omgevingstype, body.actief
    if body.instellingen is not None:
        k.instellingen = body.instellingen
    if body.token_wissen:
        k.token_versleuteld = None
    elif body.token and body.token.strip():
        k.token_versleuteld = versleutel(body.token.strip())


def _audit_detail(body: KoppelingIn) -> dict:
    d = body.model_dump(mode="json", exclude={"token"})
    d["token_gewijzigd"] = bool(body.token and body.token.strip()) or body.token_wissen
    return d


@router.get("/standaard")
def standaard(user: User = Depends(current_user)):
    """Standaardinstellingen en de Klepsy-velden per stroom (voor het scherm en de documentatie)."""
    def spec(s):
        return [{"veld": k, "verplicht": v[0], "omschrijving": v[1]} for k, v in s.items()]
    return {"instellingen": afas_sync.STANDAARD_INSTELLINGEN, "velden": {
        "grootboek": spec(af.GROOTBOEK_VELDEN), "open_posten": spec(af.OPEN_POST_VELDEN)}}


@router.get("")
def lijst(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [_ser(k) for k in db.execute(select(Koppeling).where(Koppeling.organization_id == user.organization_id)
                                        .order_by(Koppeling.id)).scalars()]


@router.post("")
def maak(body: KoppelingIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    _controleer(body)
    k = Koppeling(organization_id=user.organization_id, soort=KoppelingSoort.AFAS)
    _pas_toe(k, body)
    db.add(k)
    db.flush()
    audit.log(db, user, "koppeling.create", "koppeling", k.id, _audit_detail(body))
    db.commit()
    return _ser(k)


@router.put("/{kid}")
def wijzig(kid: int, body: KoppelingIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    _controleer(body)
    k = eigen(db.get(Koppeling, kid), user)
    _pas_toe(k, body)
    audit.log(db, user, "koppeling.update", "koppeling", k.id, _audit_detail(body))
    db.commit()
    return _ser(k)


@router.delete("/{kid}")
def verwijder(kid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Verwijdert de koppeling (en het token). Opgehaalde gegevens blijven staan."""
    k = eigen(db.get(Koppeling, kid), user)
    db.delete(k)
    audit.log(db, user, "koppeling.delete", "koppeling", kid, {"naam": k.naam})
    db.commit()
    return {"ok": True}


@router.post("/{kid}/toets")
def toets(kid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Verbinding testen: welke GetConnectors mag het token, en kloppen de veldtoewijzingen?"""
    k = eigen(db.get(Koppeling, kid), user)
    try:
        with afas_sync.client_voor(k) as c:
            res = afas_sync.toets(k, c)
    except AfasFout as e:
        return {"verbonden": False, "fout": str(e)}
    audit.log(db, user, "koppeling.toets", "koppeling", k.id, {"verbonden": True})
    db.commit()
    return res


@router.post("/{kid}/synchroniseer")
def synchroniseer(kid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    k = eigen(db.get(Koppeling, kid), user)
    try:
        with afas_sync.client_voor(k) as c:
            res = afas_sync.synchroniseer(db, k, c, user)
        db.commit()
        return {"ok": True, **res}
    except AfasFout as e:
        db.rollback()
        k = db.get(Koppeling, kid)
        afas_sync.registreer_fout(db, k, str(e))
        db.commit()
        return {"ok": False, "fout": str(e)}
