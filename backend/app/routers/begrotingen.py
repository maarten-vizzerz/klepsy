"""Begrotingsversies en de begrotingsimport in het uitwisselformaat (ONTWERP §5.1)."""
from __future__ import annotations

import io
from collections import defaultdict
from decimal import Decimal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import audit
from ..database import get_db
from ..enums import DimensionKind, ImportBron, VersionType
from ..importers import begroting as imp
from ..importers.tabel import ImportFout, lees_tabel
from ..models import (
    Account, BudgetAmount, BudgetLine, BudgetLineKenmerk, BudgetVersion, Dimension, DimensionValue, ImportBatch,
    Liquiditeitsprognose, OrgUnit, Rekeningschema, User,
)
from ..prognose import versie_jaren
from ..security import current_user
from ..serializers import d
from ._deps import INRICHTEN, eigen

router = APIRouter(prefix="/api/begrotingen", tags=["begrotingen"])


class VersieIn(BaseModel):
    naam: str = Field(min_length=1, max_length=200)
    basisjaar: int = Field(ge=2000, le=2100)
    horizon_jaren: int = Field(default=4, ge=1, le=10)
    type: VersionType = VersionType.BEGROTING


def _versie(db, user, vid) -> BudgetVersion:
    return eigen(db.get(BudgetVersion, vid), user, "Begrotingsversie niet gevonden")


def _ser(v: BudgetVersion, regels: int = 0) -> dict:
    return {"id": v.id, "naam": v.naam, "type": v.type.value, "basisjaar": v.basisjaar,
            "horizon_jaren": v.horizon_jaren, "status": v.status.value, "regels": regels,
            "created_at": v.created_at.isoformat() if v.created_at else None}


@router.get("")
def lijst(user: User = Depends(current_user), db: Session = Depends(get_db)):
    tellingen = dict(db.execute(select(BudgetLine.version_id, func.count()).group_by(BudgetLine.version_id)).all())
    rows = db.execute(select(BudgetVersion).where(BudgetVersion.organization_id == user.organization_id)
                      .order_by(BudgetVersion.id.desc())).scalars()
    return [_ser(v, tellingen.get(v.id, 0)) for v in rows]


@router.post("")
def maak(body: VersieIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    v = BudgetVersion(organization_id=user.organization_id, naam=body.naam, type=body.type,
                      basisjaar=body.basisjaar, horizon_jaren=body.horizon_jaren, created_by_id=user.id)
    db.add(v)
    db.flush()
    audit.log(db, user, "begroting.create", "budget_version", v.id, body.model_dump(mode="json"))
    db.commit()
    return _ser(v)


def _wis_regels(db: Session, vid: int) -> None:
    ids = select(BudgetLine.id).where(BudgetLine.version_id == vid)
    db.execute(delete(BudgetLineKenmerk).where(BudgetLineKenmerk.budget_line_id.in_(ids)))
    db.execute(delete(BudgetAmount).where(BudgetAmount.line_id.in_(ids)))
    db.execute(delete(BudgetLine).where(BudgetLine.version_id == vid))


@router.delete("/{vid}")
def verwijder(vid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    v = _versie(db, user, vid)
    if db.execute(select(Liquiditeitsprognose.id).where(Liquiditeitsprognose.budget_version_id == vid)).first():
        raise HTTPException(status.HTTP_409_CONFLICT, "Er zijn prognoses op deze begroting gebaseerd")
    _wis_regels(db, vid)
    db.delete(v)
    audit.log(db, user, "begroting.delete", "budget_version", vid, {"naam": v.naam})
    db.commit()
    return {"ok": True}


@router.get("/{vid}/totalen")
def totalen(vid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Baten en lasten per jaar (controle na import)."""
    _versie(db, user, vid)
    rows = db.execute(select(BudgetAmount.jaar, Account.type, func.sum(BudgetAmount.bedrag))
                      .join(BudgetLine, BudgetLine.id == BudgetAmount.line_id).join(Account)
                      .where(BudgetLine.version_id == vid).group_by(BudgetAmount.jaar, Account.type)).all()
    per: dict[int, dict] = defaultdict(lambda: {"baten": 0.0, "lasten": 0.0, "overig": 0.0})
    for jaar, typ, som in rows:
        sleutel = {"OPBRENGSTEN": "baten", "KOSTEN": "lasten"}.get(typ.value, "overig")
        per[jaar][sleutel] += d(som)
    return [{"jaar": j, **v, "saldo": v["baten"] + v["lasten"]} for j, v in sorted(per.items())]


def _sleutels(db: Session, org_id: int) -> tuple[imp.Sleutels, dict]:
    schemas = {s.code: s.id for s in db.execute(select(Rekeningschema).where(
        Rekeningschema.organization_id == org_id)).scalars()}
    reks = {(a.schema_id, a.nummer): a.id for a in db.execute(select(Account).where(
        Account.organization_id == org_id)).scalars()}
    kps = {u.code: u.id for u in db.execute(select(OrgUnit).where(
        OrgUnit.organization_id == org_id, OrgUnit.code.is_not(None))).scalars()}
    dims: dict[DimensionKind, dict[str, int]] = {DimensionKind.KOSTENDRAGER: {}, DimensionKind.SUBSIDIE: {}}
    dim_ids: dict[DimensionKind, int] = {}
    for dim in db.execute(select(Dimension).where(Dimension.organization_id == org_id)).scalars():
        dim_ids.setdefault(dim.kind, dim.id)
        for val in dim.values:
            dims.setdefault(dim.kind, {})[val.code] = val.id
    return imp.Sleutels(schemas, reks, kps, dims[DimensionKind.KOSTENDRAGER], dims[DimensionKind.SUBSIDIE]), dim_ids


def _dimensie(db: Session, org_id: int, kind: DimensionKind, dim_ids: dict) -> int:
    if kind not in dim_ids:
        dim = Dimension(organization_id=org_id, naam=kind.value.capitalize(), kind=kind)
        db.add(dim)
        db.flush()
        dim_ids[kind] = dim.id
    return dim_ids[kind]


@router.post("/{vid}/import")
async def importeer(vid: int, file: UploadFile = File(...),
                    onbekend: str = Query(imp.WEIGEREN, pattern="^(weigeren|overslaan|aanmaken)$"),
                    user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Importeert de hele begroting van deze versie (bestaande regels worden vervangen).
    `onbekend`: weigeren (default: bij fouten niets importeren), overslaan, of aanmaken
    (onbekende kostendrager-/subsidiecodes aanmaken, overige foute regels overslaan)."""
    v = _versie(db, user, vid)
    try:
        rijen = lees_tabel(await file.read(), file.filename or "", imp.VERPLICHT)
    except ImportFout as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    sleutels, dim_ids = _sleutels(db, user.organization_id)
    u = imp.valideer(rijen, sleutels, onbekend=onbekend, jaren=versie_jaren(v))
    fouten = [f.__dict__ for f in u.fouten]
    resultaat = {"regels_gelezen": u.regels_gelezen, "regels_overgeslagen": u.regels_overgeslagen,
                 "fouten": fouten[:500], "aantal_fouten": len(fouten), "geimporteerd": False}
    if onbekend == imp.WEIGEREN and u.fouten:
        return resultaat

    kd = dict(sleutels.kostendragers)
    sub = dict(sleutels.subsidies)
    for codes, kind, doel in ((u.nieuwe_kostendragers, DimensionKind.KOSTENDRAGER, kd),
                              (u.nieuwe_subsidies, DimensionKind.SUBSIDIE, sub)):
        for code in sorted(codes):
            val = DimensionValue(dimension_id=_dimensie(db, user.organization_id, kind, dim_ids), code=code, naam=code)
            db.add(val)
            db.flush()
            doel[code] = val.id

    _wis_regels(db, vid)
    batch = ImportBatch(organization_id=user.organization_id, bron=ImportBron.BEGROTING, bestandsnaam=file.filename,
                        status="verwerkt", verwerkt=True, aantal_regels=u.regels_gelezen)
    db.add(batch)
    bedragen_rijen = []
    for s, per in u.bedragen.items():
        line = BudgetLine(version_id=vid, org_unit_id=s.org_unit_id, account_id=s.account_id,
                          kostendrager_value_id=kd.get(s.kostendrager) if s.kostendrager else None,
                          subsidie_value_id=sub.get(s.subsidie) if s.subsidie else None, bron="import")
        db.add(line)
        db.flush()
        if s.looncomponent:
            db.add(BudgetLineKenmerk(budget_line_id=line.id, looncomponent_code=s.looncomponent))
        bedragen_rijen += [{"line_id": line.id, "jaar": j, "maand": m, "bedrag": b} for (j, m), b in per.items()]
    if bedragen_rijen:
        db.execute(BudgetAmount.__table__.insert(), bedragen_rijen)
    db.flush()
    audit.log(db, user, "begroting.import", "budget_version", vid,
              {"bestand": file.filename, "import_batch_id": batch.id, "regels": len(u.bedragen),
               "bedragen": len(bedragen_rijen), "overgeslagen": u.regels_overgeslagen, "onbekend": onbekend})
    db.commit()
    resultaat.update(geimporteerd=True, begrotingsregels=len(u.bedragen), bedragen=len(bedragen_rijen),
                     aangemaakt={"kostendragers": sorted(u.nieuwe_kostendragers),
                                 "subsidies": sorted(u.nieuwe_subsidies)})
    return resultaat


@router.get("/{vid}/sjabloon")
def sjabloon(vid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Excel-sjabloon in het uitwisselformaat, gevuld met de huidige regels van de versie."""
    import openpyxl
    v = _versie(db, user, vid)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Begroting"
    ws.append(["schema", "grootboek", "kostenplaats", "kostendrager", "subsidie", "jaar", "maand", "bedrag",
               "looncomponent"])
    dv = {val.id: val.code for val in db.execute(select(DimensionValue)).scalars()}
    q = (select(Rekeningschema.code, Account.nummer, OrgUnit.code, BudgetLine.kostendrager_value_id,
                BudgetLine.subsidie_value_id, BudgetAmount.jaar, BudgetAmount.maand, BudgetAmount.bedrag,
                BudgetLineKenmerk.looncomponent_code)
         .select_from(BudgetAmount).join(BudgetLine, BudgetLine.id == BudgetAmount.line_id)
         .join(Account, Account.id == BudgetLine.account_id).join(Rekeningschema, Rekeningschema.id == Account.schema_id)
         .join(OrgUnit, OrgUnit.id == BudgetLine.org_unit_id)
         .outerjoin(BudgetLineKenmerk, BudgetLineKenmerk.budget_line_id == BudgetLine.id)
         .where(BudgetLine.version_id == vid).order_by(Account.nummer, OrgUnit.code, BudgetAmount.jaar, BudgetAmount.maand))
    for sc, nr, kp, kdv, subv, j, m, b, lc in db.execute(q):
        ws.append([sc, nr, kp, dv.get(kdv), dv.get(subv), j, m, Decimal(b), lc])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    naam = f"begroting_{v.basisjaar}_{v.id}.xlsx"
    return StreamingResponse(buf, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition": f'attachment; filename="{naam}"'})
