"""Bankrekeningen en (handmatige) saldi."""
from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit
from ..database import get_db
from ..enums import SaldoBron
from ..models import Account, Bankrekening, BankMutatie, BankSaldo, OrgUnit, User
from ..security import current_user
from ..serializers import d
from ._deps import INRICHTEN, eigen

router = APIRouter(prefix="/api/bank", tags=["bank"])


class BankrekeningIn(BaseModel):
    iban: str
    naam: str = Field(min_length=1, max_length=200)
    org_unit_id: int | None = None
    account_id: int
    kredietlimiet: Decimal = Field(default=Decimal(0), ge=0)
    minimum_saldo: Decimal | None = None
    is_spaarrekening: bool = False
    actief: bool = True

    @field_validator("iban")
    @classmethod
    def _iban(cls, v: str) -> str:
        v = re.sub(r"\s+", "", v).upper()
        if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{8,30}", v):
            raise ValueError("ongeldig IBAN-formaat")
        # mod-97-controle (ISO 13616)
        num = "".join(str(int(c, 36)) for c in v[4:] + v[:4])
        if int(num) % 97 != 1:
            raise ValueError("IBAN-controlegetal klopt niet")
        return v


class SaldoIn(BaseModel):
    datum: date
    saldo: Decimal


def _ser(b: Bankrekening, laatste: BankSaldo | None) -> dict:
    return {"id": b.id, "iban": b.iban, "naam": b.naam, "org_unit_id": b.org_unit_id, "account_id": b.account_id,
            "kredietlimiet": d(b.kredietlimiet), "minimum_saldo": d(b.minimum_saldo),
            "is_spaarrekening": b.is_spaarrekening, "actief": b.actief,
            "laatste_saldo": {"datum": laatste.datum.isoformat(), "saldo": d(laatste.saldo),
                              "bron": laatste.bron.value} if laatste else None}


def _laatste(db, bid) -> BankSaldo | None:
    return db.execute(select(BankSaldo).where(BankSaldo.bankrekening_id == bid)
                      .order_by(BankSaldo.datum.desc()).limit(1)).scalar()


def _controleer(db: Session, user: User, body: BankrekeningIn, behalve: int | None = None) -> None:
    eigen(db.get(Account, body.account_id), user, "Grootboekrekening niet gevonden")
    if body.org_unit_id is not None:
        eigen(db.get(OrgUnit, body.org_unit_id), user, "Org-eenheid niet gevonden")
    dubbel = db.execute(select(Bankrekening.id).where(Bankrekening.organization_id == user.organization_id,
                                                      Bankrekening.iban == body.iban)).scalar()
    if dubbel and dubbel != behalve:
        raise HTTPException(status.HTTP_409_CONFLICT, "Deze IBAN bestaat al")


@router.get("/rekeningen")
def lijst(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Bankrekening).where(Bankrekening.organization_id == user.organization_id)
                      .order_by(Bankrekening.sort_order, Bankrekening.id)).scalars()
    return [_ser(b, _laatste(db, b.id)) for b in rows]


@router.post("/rekeningen")
def maak(body: BankrekeningIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    _controleer(db, user, body)
    b = Bankrekening(organization_id=user.organization_id, **body.model_dump())
    db.add(b)
    db.flush()
    audit.log(db, user, "bankrekening.create", "bankrekening", b.id, body.model_dump(mode="json"))
    db.commit()
    return _ser(b, None)


@router.put("/rekeningen/{bid}")
def wijzig(bid: int, body: BankrekeningIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    b = eigen(db.get(Bankrekening, bid), user)
    _controleer(db, user, body, behalve=bid)
    for k, v in body.model_dump().items():
        setattr(b, k, v)
    audit.log(db, user, "bankrekening.update", "bankrekening", bid, body.model_dump(mode="json"))
    db.commit()
    return _ser(b, _laatste(db, bid))


@router.delete("/rekeningen/{bid}")
def verwijder(bid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    b = eigen(db.get(Bankrekening, bid), user)
    if db.execute(select(BankMutatie.id).where(BankMutatie.bankrekening_id == bid)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Er zijn bankmutaties op deze rekening; zet hem op inactief")
    db.execute(delete(BankSaldo).where(BankSaldo.bankrekening_id == bid))
    db.delete(b)
    audit.log(db, user, "bankrekening.delete", "bankrekening", bid, {"iban": b.iban})
    db.commit()
    return {"ok": True}


@router.get("/rekeningen/{bid}/saldi")
def saldi(bid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    eigen(db.get(Bankrekening, bid), user)
    rows = db.execute(select(BankSaldo).where(BankSaldo.bankrekening_id == bid).order_by(BankSaldo.datum.desc())).scalars()
    return [{"id": s.id, "datum": s.datum.isoformat(), "saldo": d(s.saldo), "bron": s.bron.value} for s in rows]


@router.post("/rekeningen/{bid}/saldi")
def zet_saldo(bid: int, body: SaldoIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Handmatig (begin)saldo op een datum; een bestaand saldo op die datum wordt overschreven."""
    eigen(db.get(Bankrekening, bid), user)
    s = db.execute(select(BankSaldo).where(BankSaldo.bankrekening_id == bid, BankSaldo.datum == body.datum)).scalar()
    if s is None:
        s = BankSaldo(bankrekening_id=bid, datum=body.datum, saldo=body.saldo, bron=SaldoBron.HANDMATIG)
        db.add(s)
    else:
        s.saldo, s.bron = body.saldo, SaldoBron.HANDMATIG
    db.flush()
    audit.log(db, user, "bank_saldo.set", "bank_saldo", s.id, body.model_dump(mode="json"))
    db.commit()
    return {"id": s.id, "datum": s.datum.isoformat(), "saldo": d(s.saldo), "bron": s.bron.value}


@router.delete("/saldi/{sid}")
def verwijder_saldo(sid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    s = db.get(BankSaldo, sid)
    if s is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Saldo niet gevonden")
    eigen(db.get(Bankrekening, s.bankrekening_id), user)
    db.delete(s)
    audit.log(db, user, "bank_saldo.delete", "bank_saldo", sid, None)
    db.commit()
    return {"ok": True}
