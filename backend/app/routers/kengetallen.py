"""Kengetallen: parameters (signaleringswaarden) en de beginbalans."""
from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit, rapportage
from ..database import get_db
from ..engines.kengetallen import PARAMETERS
from ..enums import ImportBron
from ..importers import administratie as adm
from ..importers.tabel import ImportFout, lees_tabel
from ..models import BalanceEntry, ImportBatch, KengetalParameter, User
from ..security import current_user
from ._deps import INRICHTEN
from .begrotingen import _sleutels
from .realisatie import _fouten_res, _standaard_schema

router = APIRouter(prefix="/api/kengetallen", tags=["kengetallen"])


@router.get("/parameters")
def lijst(user: User = Depends(current_user), db: Session = Depends(get_db)):
    eigen = {r.code: r for r in db.execute(select(KengetalParameter).where(
        KengetalParameter.organization_id == user.organization_id)).scalars()}
    return [{"code": c, "omschrijving": oms, "standaard": float(std),
             "waarde": float(eigen[c].waarde) if c in eigen else float(std), "aangepast": c in eigen,
             "toelichting": eigen[c].toelichting if c in eigen else None}
            for c, (std, oms) in PARAMETERS.items()]


class ParameterIn(BaseModel):
    waarde: Decimal | None          # None = terug naar de standaard
    toelichting: str | None = None


@router.put("/parameters/{code}")
def zet(code: str, body: ParameterIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    if code not in PARAMETERS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Onbekende parameter")
    r = db.execute(select(KengetalParameter).where(KengetalParameter.organization_id == user.organization_id,
                                                   KengetalParameter.code == code)).scalar()
    if body.waarde is None:
        if r:
            db.delete(r)
    elif r:
        r.waarde, r.toelichting = body.waarde, body.toelichting
    else:
        db.add(KengetalParameter(organization_id=user.organization_id, code=code, waarde=body.waarde,
                                 toelichting=body.toelichting))
    audit.log(db, user, "kengetal_parameter.set", "kengetal_parameter", None, {"code": code, **body.model_dump(mode="json")})
    db.commit()
    return {"ok": True}


@router.post("/balans/import")
async def balans_import(file: UploadFile = File(...), jaar: int = Form(...), overslaan: bool = Form(False),
                        user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Beginbalans per 1 januari van `jaar` (vervangt een eerdere beginbalans van dat jaar).
    Kolommen: grootboek, bedrag (debet +) of debet/credit, [kostenplaats, schema]."""
    try:
        rijen = lees_tabel(await file.read(), file.filename or "", adm.GROOTBOEK_VERPLICHT)
    except ImportFout as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    for r in rijen:                         # boekdatum is niet nodig voor een balans
        r.waarden.setdefault("boekdatum", f"{jaar}-01-01")
    sleutels, _ = _sleutels(db, user.organization_id)
    regels, fouten = adm.valideer_grootboek(rijen, sleutels, _standaard_schema(db, user.organization_id))
    if fouten and not overslaan:
        return _fouten_res(fouten)
    db.execute(delete(BalanceEntry).where(BalanceEntry.organization_id == user.organization_id,
                                          BalanceEntry.jaar == jaar, BalanceEntry.is_beginbalans.is_(True)))
    for r in regels:
        db.add(BalanceEntry(organization_id=user.organization_id, account_id=r.account_id, org_unit_id=r.org_unit_id,
                            jaar=jaar, maand=1, bedrag=r.bedrag, is_beginbalans=True,
                            toelichting=(r.omschrijving or "")[:250] or None))
    batch = ImportBatch(organization_id=user.organization_id, bron=ImportBron.FINANCIEEL, bestandsnaam=file.filename,
                        status=f"beginbalans {jaar}", verwerkt=True, aantal_regels=len(rijen))
    db.add(batch)
    db.flush()
    totaal = sum((r.bedrag for r in regels), Decimal(0))
    audit.log(db, user, "balans.import", "import_batch", batch.id, {"jaar": jaar, "regels": len(regels)})
    db.commit()
    b = rapportage.balans(db, user.organization_id, jaar)
    return {"geimporteerd": True, "regels": len(regels), "overgeslagen": len(fouten), "controle_som": float(totaal),
            "in_balans": totaal == 0, "balans": b.__dict__ if b else None}
