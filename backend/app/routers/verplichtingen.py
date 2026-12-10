"""Verplichtingen (contracten): beheer en kasstroomvoorbeeld."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, realisatie
from ..database import get_db
from ..engines.verplichtingen import contract_kasstromen
from ..models import Account, BankMutatie, Kasstroompatroon, OrgUnit, User, Verplichting
from ..security import current_user
from ..serializers import d
from ._deps import INRICHTEN, eigen

router = APIRouter(prefix="/api/verplichtingen", tags=["verplichtingen"])


class VerplichtingIn(BaseModel):
    naam: str = Field(min_length=1, max_length=200)
    relatie_code: str | None = None
    relatie_naam: str | None = None
    tegenrekening_iban: str | None = None
    account_id: int
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    patroon_id: int | None = None
    termijnbedrag: Decimal = Field(gt=0)
    startdatum: date
    einddatum: date | None = None
    verwacht_jaarbedrag: Decimal | None = None
    indexatie_pct: Decimal = Field(default=Decimal(0), ge=0, le=1)
    indexatiemaand: int | None = Field(default=None, ge=1, le=12)
    vervangt_begroting: bool = True
    actief: bool = True

    @model_validator(mode="after")
    def _periode(self):
        if self.einddatum and self.einddatum < self.startdatum:
            raise ValueError("einddatum ligt vóór de startdatum")
        if self.tegenrekening_iban:
            self.tegenrekening_iban = self.tegenrekening_iban.replace(" ", "").upper()
        return self


def _ser(v: Verplichting) -> dict:
    return {c: (d(getattr(v, c)) if isinstance(getattr(v, c), Decimal) else
                getattr(v, c).isoformat() if isinstance(getattr(v, c), date) else getattr(v, c))
            for c in ("id", "naam", "relatie_code", "relatie_naam", "tegenrekening_iban", "account_id", "org_unit_id",
                      "kostendrager_value_id", "subsidie_value_id", "patroon_id", "termijnbedrag", "startdatum",
                      "einddatum", "verwacht_jaarbedrag", "indexatie_pct", "indexatiemaand", "vervangt_begroting", "actief")}


def _check(db: Session, user: User, body: VerplichtingIn) -> None:
    eigen(db.get(Account, body.account_id), user, "Rekening niet gevonden")
    if body.org_unit_id is not None:
        eigen(db.get(OrgUnit, body.org_unit_id), user, "Org-eenheid niet gevonden")
    if body.patroon_id is not None:
        eigen(db.get(Kasstroompatroon, body.patroon_id), user, "Patroon niet gevonden")


@router.get("")
def lijst(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Verplichting).where(Verplichting.organization_id == user.organization_id)
                      .order_by(Verplichting.startdatum, Verplichting.id)).scalars()
    return [_ser(v) for v in rows]


@router.post("")
def maak(body: VerplichtingIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    _check(db, user, body)
    v = Verplichting(organization_id=user.organization_id, **body.model_dump())
    db.add(v)
    db.flush()
    audit.log(db, user, "verplichting.create", "verplichting", v.id, body.model_dump(mode="json"))
    db.commit()
    return _ser(v)


@router.put("/{vid}")
def wijzig(vid: int, body: VerplichtingIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    v = eigen(db.get(Verplichting, vid), user)
    _check(db, user, body)
    for k, val in body.model_dump().items():
        setattr(v, k, val)
    audit.log(db, user, "verplichting.update", "verplichting", vid, body.model_dump(mode="json"))
    db.commit()
    return _ser(v)


@router.delete("/{vid}")
def verwijder(vid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    v = eigen(db.get(Verplichting, vid), user)
    if db.execute(select(BankMutatie.id).where(BankMutatie.verplichting_id == vid)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Er zijn bankmutaties aan gematcht; zet de verplichting op inactief")
    db.delete(v)
    audit.log(db, user, "verplichting.delete", "verplichting", vid, {"naam": v.naam})
    db.commit()
    return {"ok": True}


@router.get("/{vid}/kasstromen")
def kasstromen(vid: int, tot: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    eigen(db.get(Verplichting, vid), user)
    c = next((c for v, c in realisatie.contracten(db, user.organization_id) if v.id == vid), None)
    if c is None:
        return []
    eind = tot or c.eind or date(c.start.year + 2, 12, 31)
    return [{"datum": k.datum.isoformat(), "bedrag": d(k.bedrag), "detail": k.detail,
             "periode": f"{k.periode[0]}-{k.periode[1]:02d}" if k.periode else None}
            for k in contract_kasstromen(c, eind)]
