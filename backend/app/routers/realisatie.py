"""Realisatie: bankimport (CAMT.053/CSV), werklijst en handmatige classificatie,
classificatieregels, grootboekmutaties en open posten (ONTWERP §5, fase 2)."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import audit, realisatie
from ..database import get_db
from ..enums import ClassificatieBron, ImportBron
from ..importers import administratie as adm
from ..importers.bank import CSV_VERPLICHT, lees_bank_csv, lees_camt
from ..importers.tabel import ImportFout, lees_tabel
from ..models import (
    Account, Bankrekening, BankMutatie, Classificatieregel, GrootboekMutatie, ImportBatch, OpenPost, OrgUnit,
    Rekeningschema, User,
)
from ..security import current_user
from ..serializers import d
from ._deps import INRICHTEN, eigen
from .begrotingen import _sleutels

router = APIRouter(prefix="/api/realisatie", tags=["realisatie"])


def _standaard_schema(db: Session, org_id: int) -> str | None:
    s = db.execute(select(Rekeningschema).where(Rekeningschema.organization_id == org_id)
                   .order_by(Rekeningschema.standaard.desc(), Rekeningschema.id)).scalars().first()
    return s.code if s else None


# --------------------------------------------------------------------------- #
# Bank
# --------------------------------------------------------------------------- #
@router.post("/bank/import")
async def bank_import(file: UploadFile = File(...), bankrekening_id: int | None = Form(None),
                      user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    data = await file.read()
    naam = (file.filename or "").lower()
    try:
        if naam.endswith((".xml", ".053", ".camt")) or data.lstrip()[:5] == b"<?xml":
            afschriften = lees_camt(data)
        else:
            iban = eigen(db.get(Bankrekening, bankrekening_id), user).iban if bankrekening_id else None
            afschriften = lees_bank_csv(lees_tabel(data, file.filename or "", CSV_VERPLICHT), iban)
        res = realisatie.schrijf_afschriften(db, user.organization_id, afschriften, file.filename)
    except ImportFout as e:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    audit.log(db, user, "bank.import", "import_batch", res["import_batch_id"], {"bestand": file.filename, **res})
    db.commit()
    return res


def _ser_mut(m: BankMutatie) -> dict:
    return {"id": m.id, "bankrekening_id": m.bankrekening_id, "boekdatum": m.boekdatum.isoformat(), "bedrag": d(m.bedrag),
            "tegenrekening_iban": m.tegenrekening_iban, "tegenpartij_naam": m.tegenpartij_naam,
            "omschrijving": m.omschrijving, "referentie": m.referentie, "account_id": m.account_id,
            "org_unit_id": m.org_unit_id, "kostendrager_value_id": m.kostendrager_value_id,
            "subsidie_value_id": m.subsidie_value_id, "open_post_id": m.open_post_id,
            "verplichting_id": m.verplichting_id, "classificatieregel_id": m.classificatieregel_id,
            "classificatie_bron": m.classificatie_bron.value}


@router.get("/mutaties")
def mutaties(alleen_onbekend: bool = False, bankrekening_id: int | None = None, van: date | None = None,
             tot: date | None = None, limit: int = Query(500, le=5000),
             user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(BankMutatie).join(Bankrekening).where(Bankrekening.organization_id == user.organization_id)
    if alleen_onbekend:
        q = q.where(BankMutatie.classificatie_bron == ClassificatieBron.ONBEKEND)
    if bankrekening_id:
        q = q.where(BankMutatie.bankrekening_id == bankrekening_id)
    if van:
        q = q.where(BankMutatie.boekdatum >= van)
    if tot:
        q = q.where(BankMutatie.boekdatum <= tot)
    tel = dict(db.execute(select(BankMutatie.classificatie_bron, func.count()).join(Bankrekening)
                          .where(Bankrekening.organization_id == user.organization_id)
                          .group_by(BankMutatie.classificatie_bron)).all())
    rows = db.execute(q.order_by(BankMutatie.boekdatum.desc(), BankMutatie.id.desc()).limit(limit)).scalars()
    return {"tellingen": {k.value: v for k, v in tel.items()}, "mutaties": [_ser_mut(m) for m in rows]}


class ClassificatieIn(BaseModel):
    account_id: int | None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    maak_regel: bool = False     # leg vast als classificatieregel op tegenrekening/tegenpartij


@router.put("/mutaties/{mid}")
def classificeer(mid: int, body: ClassificatieIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    m = db.get(BankMutatie, mid)
    if m is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Mutatie niet gevonden")
    eigen(db.get(Bankrekening, m.bankrekening_id), user)
    if body.account_id is not None:
        eigen(db.get(Account, body.account_id), user, "Rekening niet gevonden")
    if body.org_unit_id is not None:
        eigen(db.get(OrgUnit, body.org_unit_id), user, "Org-eenheid niet gevonden")
    m.account_id, m.org_unit_id = body.account_id, body.org_unit_id
    m.kostendrager_value_id, m.subsidie_value_id = body.kostendrager_value_id, body.subsidie_value_id
    m.classificatie_bron = ClassificatieBron.HANDMATIG if body.account_id else ClassificatieBron.ONBEKEND
    m.open_post_id = m.verplichting_id = m.classificatieregel_id = None
    regel_id = None
    if body.maak_regel and body.account_id and (m.tegenrekening_iban or m.tegenpartij_naam):
        r = Classificatieregel(organization_id=user.organization_id,
                               naam=f"{m.tegenpartij_naam or m.tegenrekening_iban} (uit werklijst)", prioriteit=100,
                               tegenrekening_iban=m.tegenrekening_iban,
                               tegenpartij_bevat=None if m.tegenrekening_iban else m.tegenpartij_naam,
                               account_id=body.account_id, org_unit_id=body.org_unit_id,
                               kostendrager_value_id=body.kostendrager_value_id, subsidie_value_id=body.subsidie_value_id)
        db.add(r)
        db.flush()
        regel_id = r.id
    audit.log(db, user, "bank_mutatie.classificeer", "bank_mutatie", mid,
              {**body.model_dump(), "classificatieregel_id": regel_id})
    if regel_id:
        realisatie.matchen(db, user.organization_id)    # nieuwe regel direct toepassen op de werklijst
    db.commit()
    return {**_ser_mut(m), "nieuwe_regel_id": regel_id}


@router.post("/matchen")
def opnieuw_matchen(user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Alle niet-handmatige mutaties opnieuw matchen (na nieuwe regels, open posten of grootboek)."""
    res = realisatie.matchen(db, user.organization_id)
    audit.log(db, user, "bank.matchen", None, None, res)
    db.commit()
    return res


# --------------------------------------------------------------------------- #
# Classificatieregels
# --------------------------------------------------------------------------- #
class RegelIn(BaseModel):
    naam: str = Field(min_length=1, max_length=200)
    prioriteit: int = 100
    actief: bool = True
    bankrekening_id: int | None = None
    tegenrekening_iban: str | None = None
    tegenpartij_bevat: str | None = None
    omschrijving_regex: str | None = None
    bedrag_min: Decimal | None = None
    bedrag_max: Decimal | None = None
    account_id: int | None = None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None


def _ser_regel(r: Classificatieregel) -> dict:
    return {k: (d(v) if isinstance(v, Decimal) else v) for k, v in
            ((c, getattr(r, c)) for c in ("id", "naam", "prioriteit", "actief", "bankrekening_id", "tegenrekening_iban",
                                          "tegenpartij_bevat", "omschrijving_regex", "bedrag_min", "bedrag_max",
                                          "account_id", "org_unit_id", "kostendrager_value_id", "subsidie_value_id"))}


def _check_regel(body: RegelIn) -> None:
    import re
    if body.omschrijving_regex:
        try:
            re.compile(body.omschrijving_regex)
        except re.error as e:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Ongeldige regex: {e}")
    if not any([body.bankrekening_id, body.tegenrekening_iban, body.tegenpartij_bevat, body.omschrijving_regex,
                body.bedrag_min is not None, body.bedrag_max is not None]):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Geef minstens één criterium op")


@router.get("/regels")
def regels(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Classificatieregel).where(Classificatieregel.organization_id == user.organization_id)
                      .order_by(Classificatieregel.prioriteit, Classificatieregel.id)).scalars()
    return [_ser_regel(r) for r in rows]


@router.post("/regels")
def maak_regel(body: RegelIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    _check_regel(body)
    r = Classificatieregel(organization_id=user.organization_id, **body.model_dump())
    db.add(r)
    db.flush()
    audit.log(db, user, "classificatieregel.create", "classificatieregel", r.id, body.model_dump(mode="json"))
    db.commit()
    return _ser_regel(r)


@router.put("/regels/{rid}")
def wijzig_regel(rid: int, body: RegelIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    r = eigen(db.get(Classificatieregel, rid), user)
    _check_regel(body)
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    audit.log(db, user, "classificatieregel.update", "classificatieregel", rid, body.model_dump(mode="json"))
    db.commit()
    return _ser_regel(r)


@router.delete("/regels/{rid}")
def verwijder_regel(rid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    r = eigen(db.get(Classificatieregel, rid), user)
    db.execute(BankMutatie.__table__.update().where(BankMutatie.classificatieregel_id == rid)
               .values(classificatieregel_id=None))
    db.delete(r)
    audit.log(db, user, "classificatieregel.delete", "classificatieregel", rid, None)
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- #
# Grootboek en open posten
# --------------------------------------------------------------------------- #
def _fouten_res(fouten) -> dict:
    return {"geimporteerd": False, "aantal_fouten": len(fouten), "fouten": [f.__dict__ for f in fouten[:500]]}


@router.post("/grootboek/import")
async def grootboek_import(file: UploadFile = File(...), overslaan: bool = Form(False),
                           user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    try:
        rijen = lees_tabel(await file.read(), file.filename or "", adm.GROOTBOEK_VERPLICHT)
    except ImportFout as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    sleutels, _ = _sleutels(db, user.organization_id)
    regels, fouten = adm.valideer_grootboek(rijen, sleutels, _standaard_schema(db, user.organization_id))
    if fouten and not overslaan:
        return _fouten_res(fouten)
    batch = ImportBatch(organization_id=user.organization_id, bron=ImportBron.GROOTBOEK, bestandsnaam=file.filename,
                        status="verwerkt", verwerkt=True, aantal_regels=len(rijen))
    db.add(batch)
    db.flush()
    if regels:
        db.execute(GrootboekMutatie.__table__.insert(), [dict(
            organization_id=user.organization_id, boekdatum=r.boekdatum, account_id=r.account_id, org_unit_id=r.org_unit_id,
            kostendrager_value_id=r.kostendrager_value_id, subsidie_value_id=r.subsidie_value_id, bedrag=r.bedrag,
            dagboek=r.dagboek, boekstuk=r.boekstuk, omschrijving=(r.omschrijving or "")[:300] or None, relatie=r.relatie,
            import_batch_id=batch.id) for r in regels])
    gematcht = realisatie.matchen(db, user.organization_id)
    audit.log(db, user, "grootboek.import", "import_batch", batch.id,
              {"bestand": file.filename, "regels": len(regels), "fouten": len(fouten)})
    db.commit()
    return {"geimporteerd": True, "import_batch_id": batch.id, "regels": len(regels), "overgeslagen": len(fouten),
            "fouten": [f.__dict__ for f in fouten[:100]], "matching": gematcht}


@router.get("/batches")
def batches(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.execute(select(ImportBatch).where(ImportBatch.organization_id == user.organization_id)
                      .order_by(ImportBatch.id.desc()).limit(100)).scalars()
    return [{"id": b.id, "bron": b.bron.value, "bestandsnaam": b.bestandsnaam, "status": b.status,
             "aantal_regels": b.aantal_regels, "created_at": b.created_at.isoformat() if b.created_at else None}
            for b in rows]


@router.delete("/batches/{bid}")
def verwijder_batch(bid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Een grootboek- of bankimport terugdraaien (mutaties en saldi van die batch)."""
    from ..models import BankSaldo
    b = eigen(db.get(ImportBatch, bid), user)
    if b.bron == ImportBron.GROOTBOEK:
        db.execute(delete(GrootboekMutatie).where(GrootboekMutatie.import_batch_id == bid))
    elif b.bron == ImportBron.BANK:
        db.execute(delete(BankMutatie).where(BankMutatie.import_batch_id == bid))
        db.execute(delete(BankSaldo).where(BankSaldo.import_batch_id == bid))
    elif b.bron == ImportBron.OPEN_POSTEN:
        db.execute(BankMutatie.__table__.update().where(BankMutatie.open_post_id.in_(
            select(OpenPost.id).where(OpenPost.import_batch_id == bid))).values(open_post_id=None))
        db.execute(delete(OpenPost).where(OpenPost.import_batch_id == bid))
    else:
        raise HTTPException(status.HTTP_409_CONFLICT, "Deze import kan hier niet worden teruggedraaid")
    db.delete(b)
    audit.log(db, user, "import_batch.delete", "import_batch", bid, {"bron": b.bron.value})
    db.commit()
    return {"ok": True}


@router.post("/open-posten/import")
async def open_posten_import(file: UploadFile = File(...), peildatum: date = Form(...), overslaan: bool = Form(False),
                             user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    """Momentopname: vervangt de open posten met dezelfde peildatum."""
    try:
        rijen = lees_tabel(await file.read(), file.filename or "", adm.OPEN_POST_VERPLICHT)
    except ImportFout as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(e))
    sleutels, _ = _sleutels(db, user.organization_id)
    posten, fouten = adm.valideer_open_posten(rijen, sleutels, _standaard_schema(db, user.organization_id))
    if fouten and not overslaan:
        return _fouten_res(fouten)
    oud = select(OpenPost.id).where(OpenPost.organization_id == user.organization_id, OpenPost.peildatum == peildatum)
    db.execute(BankMutatie.__table__.update().where(BankMutatie.open_post_id.in_(oud)).values(open_post_id=None))
    db.execute(delete(OpenPost).where(OpenPost.organization_id == user.organization_id, OpenPost.peildatum == peildatum))
    batch = ImportBatch(organization_id=user.organization_id, bron=ImportBron.OPEN_POSTEN, bestandsnaam=file.filename,
                        status="verwerkt", verwerkt=True, aantal_regels=len(rijen))
    db.add(batch)
    db.flush()
    for p in posten:
        db.add(OpenPost(organization_id=user.organization_id, soort=p.soort, relatie_code=p.relatie_code,
                        relatie_naam=p.relatie_naam, factuurnummer=p.factuurnummer, factuurdatum=p.factuurdatum,
                        vervaldatum=p.vervaldatum, bedrag_open=p.bedrag_open, account_id=p.account_id,
                        org_unit_id=p.org_unit_id, kostendrager_value_id=p.kostendrager_value_id,
                        subsidie_value_id=p.subsidie_value_id, verwachte_betaaldatum=p.verwachte_betaaldatum,
                        peildatum=peildatum, import_batch_id=batch.id))
    db.flush()
    gematcht = realisatie.matchen(db, user.organization_id)
    audit.log(db, user, "open_posten.import", "import_batch", batch.id,
              {"bestand": file.filename, "peildatum": peildatum.isoformat(), "posten": len(posten), "fouten": len(fouten)})
    db.commit()
    return {"geimporteerd": True, "import_batch_id": batch.id, "posten": len(posten), "overgeslagen": len(fouten),
            "fouten": [f.__dict__ for f in fouten[:100]], "matching": gematcht}


BUCKETS = [("niet vervallen", None, 0), ("0–30 dagen", 1, 30), ("31–60 dagen", 31, 60), ("61–90 dagen", 61, 90),
           ("> 90 dagen", 91, None)]


@router.get("/open-posten")
def open_posten(peildatum: date | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Laatste momentopname (of die op `peildatum`) met ouderdomsanalyse per soort."""
    pd = peildatum or realisatie.laatste_open_posten_peildatum(db, user.organization_id)
    if pd is None:
        return {"peildatum": None, "posten": [], "ouderdom": [], "momentopnamen": []}
    posten = list(db.execute(select(OpenPost).where(OpenPost.organization_id == user.organization_id,
                                                    OpenPost.peildatum == pd)
                             .order_by(OpenPost.soort, OpenPost.vervaldatum)).scalars())
    betaald = {m: bid for m, bid in db.execute(select(BankMutatie.open_post_id, BankMutatie.id).where(
        BankMutatie.open_post_id.in_([p.id for p in posten]))).all()} if posten else {}
    ouderdom: dict[tuple, Decimal] = defaultdict(Decimal)
    uit = []
    for p in posten:
        dagen = (pd - p.vervaldatum).days if p.vervaldatum else 0
        bucket = next(n for n, lo, hi in BUCKETS if (lo is None and dagen <= 0) or
                      (lo is not None and dagen >= lo and (hi is None or dagen <= hi)))
        ouderdom[(p.soort.value, bucket)] += Decimal(p.bedrag_open)
        uit.append({"id": p.id, "soort": p.soort.value, "relatie_code": p.relatie_code, "relatie_naam": p.relatie_naam,
                    "factuurnummer": p.factuurnummer, "factuurdatum": p.factuurdatum.isoformat() if p.factuurdatum else None,
                    "vervaldatum": p.vervaldatum.isoformat() if p.vervaldatum else None, "bedrag_open": d(p.bedrag_open),
                    "verwachte_betaaldatum": p.verwachte_betaaldatum.isoformat() if p.verwachte_betaaldatum else None,
                    "dagen_vervallen": max(0, dagen), "ouderdom": bucket, "betaald_mutatie_id": betaald.get(p.id)})
    snaps = [x.isoformat() for x in db.execute(select(OpenPost.peildatum).where(
        OpenPost.organization_id == user.organization_id).distinct().order_by(OpenPost.peildatum.desc())).scalars()]
    return {"peildatum": pd.isoformat(), "posten": uit, "momentopnamen": snaps,
            "ouderdom": [{"soort": s, "bucket": n, "bedrag": d(ouderdom.get((s, n), Decimal(0)))}
                         for s in ("DEBITEUR", "CREDITEUR") for n, _, _ in BUCKETS]}


class VerwachtIn(BaseModel):
    verwachte_betaaldatum: date | None


@router.put("/open-posten/{oid}")
def verwacht(oid: int, body: VerwachtIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    p = eigen(db.get(OpenPost, oid), user)
    p.verwachte_betaaldatum = body.verwachte_betaaldatum
    audit.log(db, user, "open_post.verwachte_betaaldatum", "open_post", oid, body.model_dump(mode="json"))
    db.commit()
    return {"id": p.id, "verwachte_betaaldatum": p.verwachte_betaaldatum.isoformat() if p.verwachte_betaaldatum else None}
