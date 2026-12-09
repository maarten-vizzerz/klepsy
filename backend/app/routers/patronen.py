"""Kasstroompatronen (templates), toewijzingen, en de effectieve resolutie ('waarom')."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..database import get_db
from ..engines.patroon_resolver import PatroonResolver
from ..engines.typen import Patroon
from ..enums import Frequentie, PatroonSoort
from ..models import (
    Account, AccountGroup, BudgetVersion, Kasstroomcategorie, Kasstroompatroon, KasstroomRegel, OrgUnit,
    PatroonToewijzing, Rekeningschema, User, Verplichting,
)
from ..prognose import (
    PATROONVELDEN, genereer_voor_versie, laad_lijnen, laad_patronen, laad_toewijzingen, patroon_uit_orm, subtree,
)
from ..security import current_user
from ..serializers import d
from ._deps import INRICHTEN, eigen

router = APIRouter(prefix="/api", tags=["patronen"])


# --------------------------------------------------------------------------- #
# Templates
# --------------------------------------------------------------------------- #
class PatroonIn(BaseModel):
    code: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9_]+$")
    naam: str = Field(min_length=1, max_length=200)
    soort: PatroonSoort
    frequentie: Frequentie | None = None
    betaalmaanden: list[int] | None = None
    betaaldag: int | None = None
    vertraging_dagen: int = 0
    vertraging_maanden: int = 0
    maandprofiel: dict[str, Decimal] | None = None
    afrekenmaand: int | None = None
    afreken_vertraging_maanden: int | None = None
    btw_pct: Decimal = Decimal(0)
    btw_afdracht: bool = False
    basis_account_id: int | None = None
    basis_group_id: int | None = None
    basis_pct: Decimal | None = None
    actief: bool = True


def _ser_patroon(p: Kasstroompatroon) -> dict:
    return {"id": p.id, "code": p.code, "naam": p.naam, "soort": p.soort.value,
            "frequentie": p.frequentie.value if p.frequentie else None, "betaalmaanden": p.betaalmaanden,
            "betaaldag": p.betaaldag, "vertraging_dagen": p.vertraging_dagen,
            "vertraging_maanden": p.vertraging_maanden, "maandprofiel": p.maandprofiel,
            "afrekenmaand": p.afrekenmaand, "afreken_vertraging_maanden": p.afreken_vertraging_maanden,
            "btw_pct": d(p.btw_pct), "btw_afdracht": p.btw_afdracht, "basis_account_id": p.basis_account_id,
            "basis_group_id": p.basis_group_id, "basis_pct": d(p.basis_pct), "systeem": p.systeem,
            "actief": p.actief}


def _valideer_patroon(body: PatroonIn) -> dict:
    velden = body.model_dump()
    if velden["maandprofiel"] is not None:
        velden["maandprofiel"] = {k: str(v) for k, v in velden["maandprofiel"].items()}
    try:
        fouten = Patroon.uit_dict({k: velden[k] for k in PATROONVELDEN if k in velden}).fouten()
    except (ValueError, TypeError) as e:
        fouten = [str(e)]
    if fouten:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "; ".join(fouten))
    return velden


@router.get("/patronen")
def patronen(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Kasstroompatroon).where(Kasstroompatroon.organization_id == user.organization_id)
                      .order_by(Kasstroompatroon.systeem.desc(), Kasstroompatroon.code)).scalars()
    return [_ser_patroon(p) for p in rows]


@router.post("/patronen")
def maak_patroon(body: PatroonIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    velden = _valideer_patroon(body)
    if db.execute(select(Kasstroompatroon.id).where(Kasstroompatroon.organization_id == user.organization_id,
                                                    Kasstroompatroon.code == body.code)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, f"Patrooncode {body.code} bestaat al")
    p = Kasstroompatroon(organization_id=user.organization_id, systeem=False, **velden)
    db.add(p)
    db.flush()
    audit.log(db, user, "patroon.create", "kasstroompatroon", p.id, body.model_dump(mode="json"))
    db.commit()
    return _ser_patroon(p)


@router.put("/patronen/{pid}")
def wijzig_patroon(pid: int, body: PatroonIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Ook systeempatronen zijn instelbaar (waarden), alleen niet verwijderbaar; code ligt vast."""
    p = eigen(db.get(Kasstroompatroon, pid), user)
    velden = _valideer_patroon(body)
    velden.pop("code")
    for k, v in velden.items():
        setattr(p, k, v)
    audit.log(db, user, "patroon.update", "kasstroompatroon", pid, body.model_dump(mode="json"))
    db.commit()
    return _ser_patroon(p)


@router.delete("/patronen/{pid}")
def verwijder_patroon(pid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    p = eigen(db.get(Kasstroompatroon, pid), user)
    if p.systeem:
        raise HTTPException(status.HTTP_409_CONFLICT, "Een systeempatroon kan niet worden verwijderd")
    for model in (PatroonToewijzing, Verplichting, KasstroomRegel):
        if db.execute(select(model.id).where(model.patroon_id == pid)).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "Patroon is in gebruik; zet het op inactief")
    db.delete(p)
    audit.log(db, user, "patroon.delete", "kasstroompatroon", pid, {"code": p.code})
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Toewijzingen
# --------------------------------------------------------------------------- #
class ToewijzingIn(BaseModel):
    patroon_id: int
    schema_id: int
    account_group_id: int | None = None
    account_id: int | None = None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    looncomponent_code: str | None = Field(default=None, max_length=40)
    vanaf_jaar: int | None = None
    vanaf_maand: int | None = Field(default=None, ge=1, le=12)
    tot_jaar: int | None = None
    tot_maand: int | None = Field(default=None, ge=1, le=12)
    overrides: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _doel(self):
        if (self.account_group_id is None) == (self.account_id is None):
            raise ValueError("kies een verdichting óf een rekening")
        if self.looncomponent_code:
            self.looncomponent_code = self.looncomponent_code.strip().upper() or None
        return self


def _ser_tw(t: PatroonToewijzing) -> dict:
    return {k: getattr(t, k) for k in ("id", "patroon_id", "schema_id", "account_group_id", "account_id",
                                       "org_unit_id", "kostendrager_value_id", "subsidie_value_id",
                                       "looncomponent_code", "vanaf_jaar", "vanaf_maand", "tot_jaar", "tot_maand",
                                       "overrides")}


def _controleer_tw(db: Session, user: User, body: ToewijzingIn) -> None:
    p = eigen(db.get(Kasstroompatroon, body.patroon_id), user, "Patroon niet gevonden")
    eigen(db.get(Rekeningschema, body.schema_id), user, "Rekeningschema niet gevonden")
    if body.account_id is not None and eigen(db.get(Account, body.account_id), user).schema_id != body.schema_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Rekening hoort niet bij dit schema")
    if body.account_group_id is not None and \
            eigen(db.get(AccountGroup, body.account_group_id), user).schema_id != body.schema_id:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Verdichting hoort niet bij dit schema")
    if body.org_unit_id is not None:
        eigen(db.get(OrgUnit, body.org_unit_id), user, "Org-eenheid niet gevonden")
    try:
        fouten = patroon_uit_orm(p).met_overrides(body.overrides).fouten()
    except (ValueError, TypeError) as e:
        fouten = [str(e)]
    if fouten:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "overrides: " + "; ".join(fouten))


@router.get("/toewijzingen")
def toewijzingen(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(PatroonToewijzing).where(PatroonToewijzing.organization_id == user.organization_id)
                      .order_by(PatroonToewijzing.id)).scalars()
    return [_ser_tw(t) for t in rows]


@router.post("/toewijzingen")
def maak_tw(body: ToewijzingIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    _controleer_tw(db, user, body)
    t = PatroonToewijzing(organization_id=user.organization_id, **body.model_dump())
    db.add(t)
    db.flush()
    audit.log(db, user, "toewijzing.create", "patroon_toewijzing", t.id, body.model_dump(mode="json"))
    db.commit()
    return _ser_tw(t)


@router.put("/toewijzingen/{tid}")
def wijzig_tw(tid: int, body: ToewijzingIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    t = eigen(db.get(PatroonToewijzing, tid), user)
    _controleer_tw(db, user, body)
    for k, v in body.model_dump().items():
        setattr(t, k, v)
    audit.log(db, user, "toewijzing.update", "patroon_toewijzing", tid, body.model_dump(mode="json"))
    db.commit()
    return _ser_tw(t)


@router.delete("/toewijzingen/{tid}")
def verwijder_tw(tid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    t = eigen(db.get(PatroonToewijzing, tid), user)
    db.delete(t)
    audit.log(db, user, "toewijzing.delete", "patroon_toewijzing", tid, _ser_tw(t))
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Effectief patroon en voorbeeld
# --------------------------------------------------------------------------- #
@router.get("/patronen/effectief")
def effectief(version_id: int, jaar: int, maand: int = Query(1, ge=1, le=12), org_unit_id: int | None = None,
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Per begrotingsregel: welk patroon geldt in (jaar, maand) en waarom (welke toewijzing won)."""
    eigen(db.get(BudgetVersion, version_id), user, "Begrotingsversie niet gevonden")
    org = user.organization_id
    lijnen = laad_lijnen(db, org, version_id)
    if org_unit_id is not None:
        boom = subtree(db, org, org_unit_id)
        lijnen = [l_ for l_ in lijnen if l_.org_unit_id in boom]
    resolver = PatroonResolver(laad_toewijzingen(db, org), laad_patronen(db, org))
    codes = {p.id: p.code for p in db.execute(select(Kasstroompatroon).where(
        Kasstroompatroon.organization_id == org)).scalars()}
    accounts = {a.id: a for a in db.execute(select(Account).where(Account.organization_id == org)).scalars()}
    units = {u.id: u for u in db.execute(select(OrgUnit).where(OrgUnit.organization_id == org)).scalars()}
    uit = []
    for l_ in lijnen:
        r = resolver.resolveer(l_, (jaar, maand))
        a, u = accounts[l_.account_id], units.get(l_.org_unit_id)
        uit.append({
            "line_id": l_.id, "account_id": a.id, "rekening": f"{a.nummer} {a.omschrijving}",
            "org_unit_id": l_.org_unit_id, "kostenplaats": f"{u.code or ''} {u.naam}".strip() if u else None,
            "looncomponent": l_.looncomponent_code, "jaarbedrag": d(sum((b for (j, _), b in l_.bedragen.items()
                                                                        if j == jaar), Decimal(0))),
            "patroon": r.patroon.code or codes.get(r.patroon.id), "soort": r.patroon.soort.value,
            "toewijzing_id": r.toewijzing_id, "score": r.score, "verklaring": r.verklaring(),
            "melding": r.melding.code if r.melding else None,
            "kandidaten": [{"toewijzing_id": k.toewijzing.id, "score": k.score,
                            "patroon": codes.get(k.toewijzing.patroon_id)} for k in r.kandidaten],
        })
    uit.sort(key=lambda x: (x["rekening"], x["kostenplaats"] or ""))
    return uit


@router.get("/patronen/voorbeeld")
def voorbeeld(version_id: int, line_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Begroot maandbedrag vs. resulterende kasstroom voor één regel (incl. afgeleide basisregels)."""
    eigen(db.get(BudgetVersion, version_id), user, "Begrotingsversie niet gevonden")
    lijnen = {l_.id: l_ for l_ in laad_lijnen(db, user.organization_id, version_id)}
    if line_id not in lijnen:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Begrotingsregel niet gevonden")
    doel = lijnen[line_id]
    # basisregels voor AFGELEID: zelfde eenheid/dimensies
    mee = {i for i, l_ in lijnen.items() if l_.dimensiesleutel == doel.dimensiesleutel}
    res = genereer_voor_versie(db, user.organization_id, version_id, mee)
    begroot: dict[str, Decimal] = defaultdict(Decimal)
    for (j, m), b in doel.bedragen.items():
        begroot[f"{j}-{m:02d}"] += b
    kas: dict[str, Decimal] = defaultdict(Decimal)
    stromen = []
    for k in res.kasstromen:
        if k.herkomst_id != line_id:
            continue
        kas[f"{k.datum.year}-{k.datum.month:02d}"] += k.bedrag
        stromen.append({"datum": k.datum.isoformat(), "bedrag": d(k.bedrag), "detail": k.detail,
                        "herkomst": k.herkomst.value, "periode": list(k.periode) if k.periode else None})
    maanden = sorted(set(begroot) | set(kas))
    return {"maanden": [{"maand": m, "begroot": d(begroot.get(m, 0)), "kasstroom": d(kas.get(m, 0))} for m in maanden],
            "stromen": stromen,
            "meldingen": [m.tekst for m in res.meldingen if m.lijn_id == line_id]}


@router.get("/kasstroomcategorieen")
def categorieen(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Kasstroomcategorie).where(Kasstroomcategorie.organization_id == user.organization_id)
                      .order_by(Kasstroomcategorie.sort_order)).scalars()
    return [{"id": c.id, "parent_id": c.parent_id, "code": c.code, "naam": c.naam, "sort_order": c.sort_order}
            for c in rows]
