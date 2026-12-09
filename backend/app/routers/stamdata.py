"""Stamdata: org-boom, rekeningschema, dimensies — lezen en importeren (Futuro-formaat)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit
from ..database import get_db
from ..importers.stamdata import importeer_organisatie, importeer_rekeningschema
from ..importers.tabel import ImportFout
from ..inrichting import standaard_toewijzingen
from ..models import Account, AccountGroup, Dimension, DimensionValue, OrgUnit, Rekeningschema, User
from ..security import accessible_org_ids, current_user
from ._deps import INRICHTEN

router = APIRouter(prefix="/api", tags=["stamdata"])


@router.get("/org-units")
def org_units(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(OrgUnit).where(OrgUnit.organization_id == user.organization_id)
                      .order_by(OrgUnit.sort_order, OrgUnit.id)).scalars()
    scope = accessible_org_ids(db, user)
    return [{"id": u.id, "parent_id": u.parent_id, "naam": u.naam, "code": u.code, "level": u.level.value,
             "brin": u.brin, "begrootbaar": u.begrootbaar}
            for u in rows if scope is None or u.id in scope]


@router.get("/rekeningschema")
def rekeningschema(user: User = Depends(current_user), db: Session = Depends(get_db)):
    org = user.organization_id
    schemas = db.execute(select(Rekeningschema).where(Rekeningschema.organization_id == org)).scalars()
    groups = db.execute(select(AccountGroup).where(AccountGroup.organization_id == org)
                        .order_by(AccountGroup.sort_order)).scalars()
    accounts = db.execute(select(Account).where(Account.organization_id == org).order_by(Account.nummer)).scalars()
    return {
        "schemas": [{"id": s.id, "code": s.code, "naam": s.naam, "stelsel": s.stelsel, "standaard": s.standaard}
                    for s in schemas],
        "verdichtingen": [{"id": g.id, "schema_id": g.schema_id, "parent_id": g.parent_id, "code": g.efj_code or g.code,
                           "naam": g.naam, "level": g.level.value} for g in groups],
        "rekeningen": [{"id": a.id, "schema_id": a.schema_id, "group_id": a.group_id, "nummer": a.nummer,
                        "omschrijving": a.omschrijving, "type": a.type.value, "soort": a.soort.value}
                       for a in accounts],
    }


@router.get("/dimensies")
def dimensies(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(DimensionValue, Dimension.kind).join(Dimension)
                      .where(Dimension.organization_id == user.organization_id)).all()
    return [{"id": v.id, "kind": kind.value, "code": v.code, "naam": v.naam} for v, kind in rows]


@router.post("/stamdata/rekeningschema")
async def import_rekeningschema(file: UploadFile = File(...), code: str = Form("EFJ"),
                                naam: str = Form("Onderwijs (EFJ)"), stelsel: str = Form("EFJ"),
                                user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    try:
        res = importeer_rekeningschema(db, user.organization_id, await file.read(), code=code.strip().upper(),
                                       naam=naam.strip(), stelsel=stelsel.strip().upper())
    except ImportFout as e:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    if stelsel.strip().upper() == "EFJ":
        res["standaardinrichting"] = standaard_toewijzingen(db, user.organization_id, res["schema_id"])
    audit.log(db, user, "stamdata.import_rekeningschema", "rekeningschema", res["schema_id"],
              {"bestand": file.filename, **{k: v for k, v in res.items() if k != "standaardinrichting"}})
    db.commit()
    return res


@router.post("/stamdata/organisatie")
async def import_organisatie(file: UploadFile = File(...), user: User = Depends(INRICHTEN),
                             db: Session = Depends(get_db)):
    try:
        res = importeer_organisatie(db, user.organization_id, await file.read())
    except ImportFout as e:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    audit.log(db, user, "stamdata.import_organisatie", "org_unit", res["root_id"], {"bestand": file.filename, **res})
    db.commit()
    return res
