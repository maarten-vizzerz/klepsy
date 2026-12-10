"""Liquiditeitsprognoses: berekenen, saldoverloop (dashboard), matrix en drill-down per cel."""
from __future__ import annotations

import bisect
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import audit, prognose, rapportage
from ..database import get_db
from ..enums import PrognoseStatus, Role
from ..models import (
    Account, AccountGroup, BudgetVersion, Kasstroompatroon, KasstroomRegel, Scenario,
    Liquiditeitsprognose, OrgUnit, User,
)
from ..security import accessible_org_ids, current_user
from ..serializers import d
from ._deps import DEFINITIEF_MAKEN, INRICHTEN, eigen

router = APIRouter(prefix="/api/prognoses", tags=["prognoses"])


class PrognoseIn(BaseModel):
    naam: str = Field(min_length=1, max_length=200)
    budget_version_id: int
    peildatum: date
    horizon_maanden: int = Field(default=18, ge=1, le=120)
    weken_detail: int = Field(default=13, ge=0, le=26)
    inhaal: bool = False
    vervallen_open_post_dagen: int = Field(default=14, ge=0, le=365)
    scenario_id: int | None = None


def _prognose(db: Session, user: User, pid: int) -> Liquiditeitsprognose:
    p = eigen(db.get(Liquiditeitsprognose, pid), user, "Prognose niet gevonden")
    if user.role == Role.TOEZICHTHOUDER and p.status != PrognoseStatus.DEFINITIEF:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prognose niet gevonden")
    return p


def _ser(p: Liquiditeitsprognose, regels: int | None = None) -> dict:
    van, tot = prognose.venster(p)
    return {"id": p.id, "naam": p.naam, "budget_version_id": p.budget_version_id,
            "peildatum": p.peildatum.isoformat(), "einddatum": tot.isoformat(),
            "horizon_maanden": p.horizon_maanden, "status": p.status.value,
            "berekend_op": p.berekend_op.isoformat() if p.berekend_op else None,
            "meldingen": len(p.meldingen or []), "regels": regels, "weken_detail": p.weken_detail,
            "inhaal": p.inhaal, "vervallen_open_post_dagen": p.vervallen_open_post_dagen, "netting": p.netting,
            "scenario_id": p.scenario_id}


def _org_filter(db: Session, user: User, org_unit_id: int | None) -> set[int] | None:
    """Combineer het gekozen filter met de scope van de gebruiker (DIRECTEUR: eigen subtree)."""
    scope = accessible_org_ids(db, user)
    gekozen = prognose.subtree(db, user.organization_id, org_unit_id) if org_unit_id else None
    if scope is None:
        return gekozen
    return scope if gekozen is None else scope & gekozen


@router.get("")
def lijst(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Liquiditeitsprognose).where(Liquiditeitsprognose.organization_id == user.organization_id)
    if user.role == Role.TOEZICHTHOUDER:
        q = q.where(Liquiditeitsprognose.status == PrognoseStatus.DEFINITIEF)
    tellingen = dict(db.execute(select(KasstroomRegel.prognose_id, func.count()).group_by(KasstroomRegel.prognose_id)).all())
    return [_ser(p, tellingen.get(p.id, 0)) for p in db.execute(q.order_by(Liquiditeitsprognose.id.desc())).scalars()]


@router.post("")
def maak(body: PrognoseIn, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    eigen(db.get(BudgetVersion, body.budget_version_id), user, "Begrotingsversie niet gevonden")
    if body.scenario_id is not None:
        eigen(db.get(Scenario, body.scenario_id), user, "Scenario niet gevonden")
    p = Liquiditeitsprognose(organization_id=user.organization_id, created_by_id=user.id, **body.model_dump())
    db.add(p)
    db.flush()
    res = prognose.bereken(db, p)
    audit.log(db, user, "prognose.create", "liquiditeitsprognose", p.id, {**body.model_dump(mode="json"), **res})
    db.commit()
    return _ser(p, res["regels"])


@router.post("/{pid}/bereken")
def herbereken(pid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    p = _prognose(db, user, pid)
    try:
        res = prognose.bereken(db, p)
    except ValueError as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e))
    audit.log(db, user, "prognose.bereken", "liquiditeitsprognose", pid, res)
    db.commit()
    return _ser(p, res["regels"])


@router.post("/{pid}/definitief")
def definitief(pid: int, user: User = Depends(DEFINITIEF_MAKEN), db: Session = Depends(get_db)):
    p = _prognose(db, user, pid)
    if p.berekend_op is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Bereken de prognose eerst")
    p.status = PrognoseStatus.DEFINITIEF
    audit.log(db, user, "prognose.definitief", "liquiditeitsprognose", pid, None)
    db.commit()
    return _ser(p)


@router.delete("/{pid}")
def verwijder(pid: int, user: User = Depends(INRICHTEN), db: Session = Depends(get_db)):
    p = _prognose(db, user, pid)
    if p.status == PrognoseStatus.DEFINITIEF:
        raise HTTPException(status.HTTP_409_CONFLICT, "Een definitieve prognose wordt bewaard als snapshot")
    db.execute(delete(KasstroomRegel).where(KasstroomRegel.prognose_id == pid))
    db.delete(p)
    audit.log(db, user, "prognose.delete", "liquiditeitsprognose", pid, {"naam": p.naam})
    db.commit()
    return {"ok": True}


@router.get("/vergelijk")
def vergelijk(a: int, b: int, org_unit_id: int | None = None, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    """Afwijkingsanalyse B t.o.v. A (bv. scenario naast basis, of twee snapshots)."""
    pa, pb = _prognose(db, user, a), _prognose(db, user, b)
    return {"a": _ser(pa), "b": _ser(pb), **rapportage.vergelijk(db, pa, pb, _org_filter(db, user, org_unit_id))}


@router.get("/{pid}/overzicht")
def overzicht(pid: int, per: str = Query("jaar", pattern="^(jaar|maand)$"), org_unit_id: int | None = None,
              user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Kasstroomoverzicht in jaarverslag-indeling (directe methode)."""
    p = _prognose(db, user, pid)
    return {"prognose": _ser(p), **rapportage.overzicht(db, p, per, _org_filter(db, user, org_unit_id))}


@router.get("/{pid}/kengetallen")
def kengetallen(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return rapportage.kengetallen_voor(db, _prognose(db, user, pid))


@router.get("/{pid}/export.xlsx")
def export(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from fastapi.responses import Response
    p = _prognose(db, user, pid)
    naam = "".join(ch if ch.isalnum() else "_" for ch in p.naam)[:60]
    audit.log(db, user, "prognose.export", "liquiditeitsprognose", pid, {"formaat": "xlsx"})
    db.commit()
    return Response(rapportage.excel(db, p), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{naam}.xlsx"'})


@router.get("/{pid}/meldingen")
def meldingen(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _prognose(db, user, pid)
    per: dict[str, int] = defaultdict(int)
    for m in p.meldingen or []:
        per[m["code"]] += 1
    return {"per_code": dict(per), "meldingen": (p.meldingen or [])[:1000]}


@router.get("/{pid}/saldo")
def saldo(pid: int, org_unit_id: int | None = None, user: User = Depends(current_user),
          db: Session = Depends(get_db)):
    """Saldoverloop per maand + per dag, laagste punt, signaleringen. Met org-filter worden alleen
    de kasstromen van die eenheid getoond, op het beginsaldo van de hele organisatie."""
    p = _prognose(db, user, pid)
    v = prognose.saldoverloop(db, p, _org_filter(db, user, org_unit_id))
    return {
        "peildatum": v.peildatum.isoformat(), "einddatum": v.einddatum.isoformat(),
        "beginsaldo": d(v.beginsaldo), "begin_beschikbaar": d(v.begin_beschikbaar),
        "minimum": d(v.minimum), "ondergrens": d(v.ondergrens),
        "maanden": [{"periode": f"{m.periode[0]}-{m.periode[1]:02d}", "ontvangsten": d(m.ontvangsten),
                     "uitgaven": d(m.uitgaven), "saldo": d(m.saldo_eind), "beschikbaar": d(m.beschikbaar_eind),
                     "laagste": d(m.laagste_beschikbaar)} for m in v.maanden],
        "dagen": [{"datum": dt.isoformat(), "beschikbaar": d(s)} for dt, s in v.dagen],
        "laagste": {"datum": v.laagste[0].isoformat(), "saldo": d(v.laagste[1])},
        "signaleringen": [{"code": s.code, "datum": s.datum.isoformat() if s.datum else None, "saldo": d(s.saldo),
                           "tekst": s.tekst} for s in v.signaleringen],
        "meldingen": len(p.meldingen or []),
    }


@router.get("/{pid}/matrix")
def matrix(pid: int, org_unit_id: int | None = None, weken: bool = False, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    """Kasstromen per kasstroomcategorie × rekening × kolom (met `weken`: eerst `weken_detail`
    weken, dan maanden), plus het eindsaldo (direct beschikbaar) per kolom."""
    p = _prognose(db, user, pid)
    org = user.organization_id
    kols = prognose.kolommen(p, p.weken_detail if weken else 0)
    filt = _org_filter(db, user, org_unit_id)
    q = (select(KasstroomRegel.kasstroomcategorie_id, KasstroomRegel.account_id, KasstroomRegel.herkomst,
                KasstroomRegel.datum, func.sum(KasstroomRegel.bedrag))
         .where(KasstroomRegel.prognose_id == pid)
         .group_by(KasstroomRegel.kasstroomcategorie_id, KasstroomRegel.account_id, KasstroomRegel.herkomst,
                   KasstroomRegel.datum))
    if filt is not None:
        q = q.where(KasstroomRegel.org_unit_id.in_(filt))
    eindes = [k["tot"] for k in kols]

    def kolom_van(dt):
        i = bisect.bisect_left(eindes, dt)
        return kols[i]["key"] if i < len(kols) and dt >= kols[i]["van"] else None

    cellen: dict[tuple, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for cat, acc, herk, dt, som in db.execute(q):
        k = kolom_van(dt)
        if k:
            cellen[(cat, acc, herk.value if acc is None else None)][k] += d(som)
    gpad = prognose.groep_paden(db, org)
    accounts = {a.id: a for a in db.execute(select(Account).where(Account.organization_id == org)).scalars()}
    groepen = {g.id: g for g in db.execute(select(AccountGroup).where(AccountGroup.organization_id == org)).scalars()}
    zonder = {"OPEN_POST": "Open posten (zonder grootboekrekening)", "VERPLICHTING": "Verplichtingen",
              "HANDMATIG": "Handmatige correcties"}
    rijen = []
    for (cat, acc, herk), waarden in cellen.items():
        a = accounts.get(acc)
        pad = gpad.get(a.group_id, ()) if a and a.group_id else ()
        rijen.append({"categorie_id": cat, "account_id": acc, "herkomst": herk,
                      "rekening": f"{a.nummer} {a.omschrijving}" if a else zonder.get(herk, "(geen rekening)"),
                      "nummer": a.nummer if a else "~",
                      "groep_pad": [{"id": g, "code": groepen[g].efj_code or groepen[g].code, "naam": groepen[g].naam}
                                    for g in pad if g in groepen],
                      "waarden": dict(waarden)})
    rijen.sort(key=lambda r: r["nummer"])
    # eindsaldo per kolom uit de dagreeks van de saldo-engine
    v = prognose.saldoverloop(db, p, filt)
    dagen = v.dagen
    saldo_kol, i, laatste = {}, 0, v.begin_beschikbaar
    for k in kols:
        while i < len(dagen) and dagen[i][0] <= k["tot"]:
            laatste = dagen[i][1]
            i += 1
        saldo_kol[k["key"]] = d(laatste)
    return {"kolommen": [{"key": k["key"], "label": k["label"], "type": k["type"], "van": k["van"].isoformat(),
                          "tot": k["tot"].isoformat()} for k in kols],
            "perioden": [k["key"] for k in kols], "rijen": rijen, "saldo": saldo_kol}


@router.get("/{pid}/cel")
def cel(pid: int, van: date, tot: date, account_id: int | None = None, categorie_id: int | None = None,
        herkomst: str | None = None, org_unit_id: int | None = None,
        user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Drill-down: de afzonderlijke kasstroomregels achter een cel (datumbereik), met herkomst."""
    p = _prognose(db, user, pid)
    q = select(KasstroomRegel).where(KasstroomRegel.prognose_id == pid, KasstroomRegel.datum >= van,
                                     KasstroomRegel.datum <= tot)
    if account_id is not None:
        q = q.where(KasstroomRegel.account_id == account_id)
    elif herkomst:
        q = q.where(KasstroomRegel.account_id.is_(None), KasstroomRegel.herkomst == herkomst)
    if categorie_id is not None:
        q = q.where(KasstroomRegel.kasstroomcategorie_id == categorie_id)
    filt = _org_filter(db, user, org_unit_id)
    if filt is not None:
        q = q.where(KasstroomRegel.org_unit_id.in_(filt))
    regels = list(db.execute(q.order_by(KasstroomRegel.datum, KasstroomRegel.id).limit(2000)).scalars())
    units = {u.id: u for u in db.execute(select(OrgUnit).where(OrgUnit.organization_id == p.organization_id)).scalars()}
    codes = {x.id: x.code for x in db.execute(select(Kasstroompatroon).where(
        Kasstroompatroon.organization_id == p.organization_id)).scalars()}
    return [{"id": r.id, "datum": r.datum.isoformat(), "bedrag": d(r.bedrag), "herkomst": r.herkomst.value,
             "herkomst_id": r.herkomst_id, "patroon": codes.get(r.patroon_id), "toewijzing_id": r.toewijzing_id,
             "periode": f"{r.periode_jaar}-{r.periode_maand:02d}" if r.periode_jaar else None,
             "kostenplaats": (f"{units[r.org_unit_id].code or ''} {units[r.org_unit_id].naam}".strip()
                              if r.org_unit_id in units else None),
             "bankrekening_id": r.bankrekening_id} for r in regels]
