"""Scenario's, scenariomutaties en handmatige correcties."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit
from ..database import get_db
from ..enums import ScenarioMutatieSoort
from ..models import (
    Account, AccountGroup, HandmatigeCorrectie, Kasstroompatroon, Liquiditeitsprognose, OrgUnit, Scenario,
    ScenarioMutatie, User,
)
from ..security import current_user
from ..serializers import d
from ._deps import INRICHTEN, eigen

router = APIRouter(prefix="/api", tags=["scenarios"])


class ScenarioIn(BaseModel):
    naam: str = Field(min_length=1, max_length=200)
    omschrijving: str | None = None


class MutatieIn(BaseModel):
    soort: ScenarioMutatieSoort
    account_group_id: int | None = None
    account_id: int | None = None
    org_unit_id: int | None = None
    vanaf_jaar: int | None = None
    vanaf_maand: int | None = Field(default=None, ge=1, le=12)
    tot_jaar: int | None = None
    tot_maand: int | None = Field(default=None, ge=1, le=12)
    percentage: Decimal | None = Field(default=None, ge=-1, le=10)
    bedrag: Decimal | None = None
    patroon_id: int | None = None

    @model_validator(mode="after")
    def _check(self):
        if (self.account_group_id is None) == (self.account_id is None):
            raise ValueError("kies een verdichting óf een rekening")
        if self.soort == ScenarioMutatieSoort.PERCENTAGE and self.percentage is None:
            raise ValueError("percentage ontbreekt")
        if self.soort == ScenarioMutatieSoort.BEDRAG:
            if not self.bedrag:
                raise ValueError("bedrag ontbreekt")
            if self.account_id is None:
                raise ValueError("een vast bedrag hoort op een rekening, niet op een verdichting")
        if self.soort == ScenarioMutatieSoort.PATROONWISSEL and self.patroon_id is None:
            raise ValueError("patroon ontbreekt")
        return self


class CorrectieIn(BaseModel):
    scenario_id: int | None = None
    datum: date
    bedrag: Decimal
    omschrijving: str = Field(min_length=1, max_length=300)
    toelichting: str = Field(min_length=3)
    account_id: int | None = None
    org_unit_id: int | None = None


def _ser_mut(m: ScenarioMutatie) -> dict:
    return {"id": m.id, "soort": m.soort.value, "account_group_id": m.account_group_id, "account_id": m.account_id,
            "org_unit_id": m.org_unit_id, "vanaf_jaar": m.vanaf_jaar, "vanaf_maand": m.vanaf_maand,
            "tot_jaar": m.tot_jaar, "tot_maand": m.tot_maand, "percentage": d(m.percentage), "bedrag": d(m.bedrag),
            "patroon_id": m.patroon_id}


def _ser(s: Scenario, db: Session) -> dict:
    muts = db.execute(select(ScenarioMutatie).where(ScenarioMutatie.scenario_id == s.id).order_by(ScenarioMutatie.id)).scalars()
    return {"id": s.id, "naam": s.naam, "omschrijving": s.omschrijving, "mutaties": [_ser_mut(m) for m in muts]}


@router.get("/scenarios")
def lijst(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Scenario).where(Scenario.organization_id == user.organization_id).order_by(Scenario.id)).scalars()
    return [_ser(s, db) for s in rows]


@router.post("/scenarios")
def maak(body: ScenarioIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    s = Scenario(organization_id=user.organization_id, **body.model_dump())
    db.add(s)
    db.flush()
    audit.log(db, user, "scenario.create", "scenario", s.id, body.model_dump())
    db.commit()
    return _ser(s, db)


@router.delete("/scenarios/{sid}")
def verwijder(sid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    s = eigen(db.get(Scenario, sid), user)
    if db.execute(select(Liquiditeitsprognose.id).where(Liquiditeitsprognose.scenario_id == sid)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Er zijn prognoses met dit scenario")
    db.execute(delete(ScenarioMutatie).where(ScenarioMutatie.scenario_id == sid))
    db.execute(delete(HandmatigeCorrectie).where(HandmatigeCorrectie.scenario_id == sid))
    db.delete(s)
    audit.log(db, user, "scenario.delete", "scenario", sid, {"naam": s.naam})
    db.commit()
    return {"ok": True}


@router.post("/scenarios/{sid}/mutaties")
def maak_mutatie(sid: int, body: MutatieIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    eigen(db.get(Scenario, sid), user)
    if body.account_id is not None:
        eigen(db.get(Account, body.account_id), user, "Rekening niet gevonden")
    if body.account_group_id is not None:
        eigen(db.get(AccountGroup, body.account_group_id), user, "Verdichting niet gevonden")
    if body.org_unit_id is not None:
        eigen(db.get(OrgUnit, body.org_unit_id), user, "Org-eenheid niet gevonden")
    if body.patroon_id is not None:
        eigen(db.get(Kasstroompatroon, body.patroon_id), user, "Patroon niet gevonden")
    m = ScenarioMutatie(scenario_id=sid, **body.model_dump())
    db.add(m)
    db.flush()
    audit.log(db, user, "scenario_mutatie.create", "scenario_mutatie", m.id, body.model_dump(mode="json"))
    db.commit()
    return _ser_mut(m)


@router.delete("/scenario-mutaties/{mid}")
def verwijder_mutatie(mid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    m = db.get(ScenarioMutatie, mid)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mutatie niet gevonden")
    eigen(db.get(Scenario, m.scenario_id), user)
    db.delete(m)
    audit.log(db, user, "scenario_mutatie.delete", "scenario_mutatie", mid, None)
    db.commit()
    return {"ok": True}


def _ser_corr(c: HandmatigeCorrectie) -> dict:
    return {"id": c.id, "scenario_id": c.scenario_id, "datum": c.datum.isoformat(), "bedrag": d(c.bedrag),
            "omschrijving": c.omschrijving, "toelichting": c.toelichting, "account_id": c.account_id,
            "org_unit_id": c.org_unit_id}


@router.get("/correcties")
def correcties(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(HandmatigeCorrectie).where(HandmatigeCorrectie.organization_id == user.organization_id)
                      .order_by(HandmatigeCorrectie.datum)).scalars()
    return [_ser_corr(c) for c in rows]


@router.post("/correcties")
def maak_correctie(body: CorrectieIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    if body.scenario_id is not None:
        eigen(db.get(Scenario, body.scenario_id), user, "Scenario niet gevonden")
    if body.account_id is not None:
        eigen(db.get(Account, body.account_id), user, "Rekening niet gevonden")
    c = HandmatigeCorrectie(organization_id=user.organization_id, created_by_id=user.id, **body.model_dump())
    db.add(c)
    db.flush()
    audit.log(db, user, "correctie.create", "handmatige_correctie", c.id, body.model_dump(mode="json"))
    db.commit()
    return _ser_corr(c)


@router.delete("/correcties/{cid}")
def verwijder_correctie(cid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    c = eigen(db.get(HandmatigeCorrectie, cid), user)
    db.delete(c)
    audit.log(db, user, "correctie.delete", "handmatige_correctie", cid, _ser_corr(c))
    db.commit()
    return {"ok": True}
