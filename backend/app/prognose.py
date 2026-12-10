"""Prognoseservice: laadt data uit de DB, vertaalt naar engine-dataclasses, roept de engines aan
en schrijft de uitkomst weg als `kasstroom_regel`. Alle rekenlogica zit in app/engines/."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from .engines import saldo as saldo_engine
from .engines import scenario as scenario_engine
from .engines.categorie import CategorieToewijzing, Rekening, categorie_per_rekening
from .engines.kalender import maandeinde, plus_maanden
from .engines.kasstroom_generator import Resultaat, genereer
from .engines.netting import OPEN_POST, REALISATIE, VERPLICHTING, Opmaker, net, open_post_kasstromen
from .engines.verplichtingen import contract_kasstromen
from .engines.typen import Investering, Kasstroom, Lijn, Melding, Patroon, Toewijzing
from .enums import Herkomst, PrognoseStatus
from .models import (
    Account, AccountGroup, Bankrekening, BankMutatie, BankSaldo, HandmatigeCorrectie, ScenarioMutatie, BudgetAmount, BudgetLine, BudgetLineKenmerk,
    BudgetVersion, Investment, InvestmentCategory, Kasstroomcategorie, KasstroomcategorieToewijzing,
    Kasstroompatroon, KasstroomRegel, Liquiditeitsprognose, OrgUnit, PatroonToewijzing,
)

PATROONVELDEN = ("id", "code", "soort", "frequentie", "betaalmaanden", "betaaldag", "vertraging_dagen",
                 "vertraging_maanden", "maandprofiel", "afrekenmaand", "afreken_vertraging_maanden", "btw_pct",
                 "btw_afdracht", "basis_account_id", "basis_group_id", "basis_pct")


# --------------------------------------------------------------------------- #
# Bomen
# --------------------------------------------------------------------------- #
def _paden(ouders: dict[int, int | None]) -> dict[int, tuple[int, ...]]:
    """{id: (wortel, …, id)} uit {id: parent_id}. Bestand tegen kringen en ontbrekende ouders."""
    uit: dict[int, tuple[int, ...]] = {}
    for i in ouders:
        keten: list[int] = []
        cur: int | None = i
        prefix: tuple[int, ...] = ()
        while cur is not None and cur in ouders and cur not in keten:
            if cur in uit:
                prefix = uit[cur]
                break
            keten.append(cur)
            cur = ouders[cur]
        for k, knoop in enumerate(reversed(keten)):
            uit[knoop] = prefix + tuple(reversed(keten))[: k + 1]
    return uit


def org_paden(db: Session, org_id: int) -> dict[int, tuple[int, ...]]:
    rows = db.execute(select(OrgUnit.id, OrgUnit.parent_id).where(OrgUnit.organization_id == org_id)).all()
    return _paden({i: p for i, p in rows})


def groep_paden(db: Session, org_id: int) -> dict[int, tuple[int, ...]]:
    rows = db.execute(select(AccountGroup.id, AccountGroup.parent_id)
                      .where(AccountGroup.organization_id == org_id)).all()
    return _paden({i: p for i, p in rows})


def subtree(db: Session, org_id: int, root_id: int) -> set[int]:
    return {uid for uid, pad in org_paden(db, org_id).items() if root_id in pad}


# --------------------------------------------------------------------------- #
# Laden
# --------------------------------------------------------------------------- #
def patroon_uit_orm(p: Kasstroompatroon) -> Patroon:
    return Patroon.uit_dict({k: getattr(p, k) for k in PATROONVELDEN})


def laad_patronen(db: Session, org_id: int) -> dict[int, Patroon]:
    rows = db.execute(select(Kasstroompatroon).where(Kasstroompatroon.organization_id == org_id)).scalars()
    return {p.id: patroon_uit_orm(p) for p in rows}


def toewijzing_uit_orm(t: PatroonToewijzing) -> Toewijzing:
    vanaf = (t.vanaf_jaar, t.vanaf_maand or 1) if t.vanaf_jaar else None
    tot = (t.tot_jaar, t.tot_maand or 12) if t.tot_jaar else None
    return Toewijzing(id=t.id, patroon_id=t.patroon_id, schema_id=t.schema_id, account_id=t.account_id,
                      account_group_id=t.account_group_id, org_unit_id=t.org_unit_id,
                      kostendrager_value_id=t.kostendrager_value_id, subsidie_value_id=t.subsidie_value_id,
                      looncomponent_code=t.looncomponent_code, vanaf=vanaf, tot=tot, overrides=t.overrides)


def laad_toewijzingen(db: Session, org_id: int) -> list[Toewijzing]:
    rows = db.execute(select(PatroonToewijzing).where(PatroonToewijzing.organization_id == org_id)).scalars()
    return [toewijzing_uit_orm(t) for t in rows]


def laad_lijnen(db: Session, org_id: int, version_id: int, line_ids: set[int] | None = None) -> list[Lijn]:
    accounts = {a.id: a for a in db.execute(select(Account).where(Account.organization_id == org_id)).scalars()}
    gpad = groep_paden(db, org_id)
    opad = org_paden(db, org_id)
    q = select(BudgetLine, BudgetLineKenmerk.looncomponent_code).outerjoin(
        BudgetLineKenmerk, BudgetLineKenmerk.budget_line_id == BudgetLine.id).where(BudgetLine.version_id == version_id)
    if line_ids is not None:
        q = q.where(BudgetLine.id.in_(line_ids))
    regels = db.execute(q).all()
    ids = [bl.id for bl, _ in regels]
    bedragen: dict[int, dict] = defaultdict(dict)
    if ids:
        for lid, j, m, b in db.execute(select(BudgetAmount.line_id, BudgetAmount.jaar, BudgetAmount.maand,
                                              BudgetAmount.bedrag).where(BudgetAmount.line_id.in_(ids))):
            bedragen[lid][(j, m)] = Decimal(b)
    uit = []
    for bl, lc in regels:
        acc = accounts[bl.account_id]
        uit.append(Lijn(id=bl.id, schema_id=acc.schema_id, account_id=acc.id, account_type=acc.type,
                        group_pad=gpad.get(acc.group_id, ()) if acc.group_id else (),
                        org_pad=opad.get(bl.org_unit_id, (bl.org_unit_id,)), bedragen=bedragen[bl.id],
                        kostendrager_value_id=bl.kostendrager_value_id, subsidie_value_id=bl.subsidie_value_id,
                        looncomponent_code=lc))
    return uit


def niet_kas_rekeningen(db: Session, org_id: int) -> set[int]:
    rows = db.execute(select(InvestmentCategory.afschrijvingslast_account_id)
                      .where(InvestmentCategory.organization_id == org_id)).scalars()
    return {r for r in rows if r}


def laad_investeringen(db: Session, org_id: int, version_id: int) -> list[Investering]:
    cats = {c.id: c for c in db.execute(select(InvestmentCategory)
                                        .where(InvestmentCategory.organization_id == org_id)).scalars()}
    rows = db.execute(select(Investment).where(Investment.organization_id == org_id,
                                               Investment.version_id == version_id,
                                               Investment.is_realisatie.is_(False))).scalars()
    return [Investering(i.id, i.org_unit_id, cats[i.category_id].activa_account_id if i.category_id in cats else None,
                        Decimal(i.bedrag), (i.aanschaf_jaar, i.aanschaf_maand), i.status)
            for i in rows]


def categorie_map(db: Session, org_id: int) -> tuple[dict[int, int | None], list[Melding]]:
    gpad = groep_paden(db, org_id)
    reks = [Rekening(a.id, a.schema_id, gpad.get(a.group_id, ()) if a.group_id else ())
            for a in db.execute(select(Account).where(Account.organization_id == org_id)).scalars()]
    tw = [CategorieToewijzing(t.id, t.categorie_id, t.schema_id, t.account_id, t.account_group_id)
          for t in db.execute(select(KasstroomcategorieToewijzing)
                              .where(KasstroomcategorieToewijzing.organization_id == org_id)).scalars()]
    return categorie_per_rekening(reks, tw)


def bankrekening_voor(org_pad: tuple[int, ...] | None, rekeningen: list[Bankrekening]) -> int | None:
    """Fase 1: de (niet-spaar)rekening van de diepste eigenaar op het org-pad; anders de enige
    rekening zonder eigenaar; anders niet toegewezen."""
    betaal = [r for r in rekeningen if r.actief and not r.is_spaarrekening]
    if org_pad:
        for uid in reversed(org_pad):
            eigen = [r for r in betaal if r.org_unit_id == uid]
            if eigen:
                return eigen[0].id
    zonder = [r for r in betaal if r.org_unit_id is None]
    return zonder[0].id if len(zonder) == 1 else None


# --------------------------------------------------------------------------- #
# Berekenen
# --------------------------------------------------------------------------- #
def venster(p: Liquiditeitsprognose) -> tuple[date, date]:
    return p.peildatum, maandeinde(plus_maanden((p.peildatum.year, p.peildatum.month), p.horizon_maanden - 1))


def genereer_voor_versie(db: Session, org_id: int, version_id: int, line_ids: set[int] | None = None) -> Resultaat:
    return genereer(laad_lijnen(db, org_id, version_id, line_ids), laad_toewijzingen(db, org_id),
                    laad_patronen(db, org_id), investeringen=[] if line_ids else laad_investeringen(db, org_id, version_id),
                    niet_kas_account_ids=niet_kas_rekeningen(db, org_id))


def _melding_dict(m: Melding) -> dict:
    d = asdict(m)
    d["periode"] = list(m.periode) if m.periode else None
    d["toewijzing_ids"] = list(m.toewijzing_ids)
    return d


def realisatie_opmakers(db: Session, org_id: int, tot: date) -> list[Opmaker]:
    """Geclassificeerde bankmutaties t/m `tot` als opmakers (cash-realisatie)."""
    rows = db.execute(select(BankMutatie.boekdatum, BankMutatie.bedrag, BankMutatie.account_id, BankMutatie.org_unit_id,
                             BankMutatie.kostendrager_value_id, BankMutatie.subsidie_value_id)
                      .join(Bankrekening).where(Bankrekening.organization_id == org_id, BankMutatie.boekdatum <= tot,
                                                BankMutatie.account_id.is_not(None))).all()
    return [Opmaker(d, Decimal(b), REALISATIE, a, o, kd, sub) for d, b, a, o, kd, sub in rows]


def laad_scenario_mutaties(db: Session, scenario_id: int) -> list[scenario_engine.Mutatie]:
    rows = db.execute(select(ScenarioMutatie).where(ScenarioMutatie.scenario_id == scenario_id)).scalars()
    return [scenario_engine.Mutatie(m.id, m.soort, m.account_id, m.account_group_id, m.org_unit_id,
                                    (m.vanaf_jaar, m.vanaf_maand or 1) if m.vanaf_jaar else None,
                                    (m.tot_jaar, m.tot_maand or 12) if m.tot_jaar else None,
                                    Decimal(m.percentage) if m.percentage is not None else None,
                                    Decimal(m.bedrag) if m.bedrag is not None else None, m.patroon_id) for m in rows]


def rekening_info(db: Session, org_id: int) -> dict[int, scenario_engine.RekeningInfo]:
    gpad = groep_paden(db, org_id)
    return {a.id: scenario_engine.RekeningInfo(a.schema_id, a.type, gpad.get(a.group_id, ()) if a.group_id else ())
            for a in db.execute(select(Account).where(Account.organization_id == org_id)).scalars()}


def wortel_org(db: Session, org_id: int) -> int | None:
    return db.execute(select(OrgUnit.id).where(OrgUnit.organization_id == org_id, OrgUnit.parent_id.is_(None))
                      .order_by(OrgUnit.id)).scalars().first()


def correctie_stromen(db: Session, org_id: int, scenario_id: int | None) -> list[Kasstroom]:
    """Handmatige correcties: die zonder scenario gelden altijd, scenariocorrecties alleen in dat scenario."""
    q = select(HandmatigeCorrectie).where(HandmatigeCorrectie.organization_id == org_id)
    q = q.where(or_(HandmatigeCorrectie.scenario_id.is_(None), HandmatigeCorrectie.scenario_id == scenario_id)) \
        if scenario_id else q.where(HandmatigeCorrectie.scenario_id.is_(None))
    return [Kasstroom(c.datum, Decimal(c.bedrag), Herkomst.HANDMATIG, c.id, c.account_id, c.org_unit_id,
                      detail=c.omschrijving[:60]) for c in db.execute(q).scalars()]


def bereken(db: Session, p: Liquiditeitsprognose) -> dict:
    """(Her)bereken een CONCEPT-prognose in drie lagen (ONTWERP §1.2):
    verwacht (begroting × patronen) wordt opgemaakt door realisatie (bankmutaties t/m de
    peildatum), open posten en verplichtingen; die laatste twee zijn ook zelf kasstromen."""
    from .realisatie import contracten, open_post_dc, open_posten

    if p.status == PrognoseStatus.DEFINITIEF:
        raise ValueError("Een definitieve prognose is bevroren en kan niet opnieuw worden berekend")
    org_id = p.organization_id
    van, tot = venster(p)
    lijnen = laad_lijnen(db, org_id, p.budget_version_id)
    toewijzingen = laad_toewijzingen(db, org_id)
    synthetisch: dict[int, int] = {}
    if p.scenario_id:
        lijnen, extra, synthetisch = scenario_engine.pas_toe(
            lijnen, laad_scenario_mutaties(db, p.scenario_id), rekening_info(db, org_id),
            {g.id: g.schema_id for g in db.execute(select(AccountGroup).where(AccountGroup.organization_id == org_id)).scalars()},
            org_paden(db, org_id), wortel_org(db, org_id), ((van.year, van.month), (tot.year, tot.month)))
        toewijzingen += extra
    res = genereer(lijnen, toewijzingen, laad_patronen(db, org_id),
                   investeringen=laad_investeringen(db, org_id, p.budget_version_id),
                   niet_kas_account_ids=niet_kas_rekeningen(db, org_id))
    res.kasstromen = scenario_engine.markeer_scenario(res.kasstromen, synthetisch)

    # vastliggend: open posten (momentopname op/vóór peildatum) en verplichtingen
    op_stromen = open_post_kasstromen([open_post_dc(x) for x in open_posten(db, org_id, p.peildatum)], p.peildatum,
                                      vervallen_dagen=p.vervallen_open_post_dagen)
    vp_stromen, vervangend = [], []
    for v, c in contracten(db, org_id):
        for k in contract_kasstromen(c, tot):
            if k.datum > p.peildatum:
                vp_stromen.append(k)
                if c.vervangt_begroting:
                    vervangend.append(k)

    opmakers = realisatie_opmakers(db, org_id, p.peildatum)
    opmakers += [Opmaker(k.datum, k.bedrag, OPEN_POST, k.account_id, k.org_unit_id, k.kostendrager_value_id,
                         k.subsidie_value_id) for k in op_stromen]
    opmakers += [Opmaker(k.datum, k.bedrag, VERPLICHTING, k.account_id, k.org_unit_id, k.kostendrager_value_id,
                         k.subsidie_value_id) for k in vervangend]
    netto = net(res.kasstromen, opmakers, p.peildatum, inhaal=p.inhaal, org_paden=org_paden(db, org_id))
    alle = netto.kasstromen + op_stromen + vp_stromen + correctie_stromen(db, org_id, p.scenario_id)

    cat, cat_meld = categorie_map(db, org_id)
    inv_cat = db.execute(select(Kasstroomcategorie.id).where(Kasstroomcategorie.organization_id == org_id,
                                                             Kasstroomcategorie.code == "INVESTERINGEN")).scalar()
    opad = org_paden(db, org_id)
    banken = list(db.execute(select(Bankrekening).where(Bankrekening.organization_id == org_id)
                             .order_by(Bankrekening.sort_order, Bankrekening.id)).scalars())

    db.execute(delete(KasstroomRegel).where(KasstroomRegel.prognose_id == p.id))
    regels = []
    buiten = 0
    for k in alle:
        if not (van < k.datum <= tot):
            buiten += 1
            continue
        categorie = inv_cat if k.herkomst == Herkomst.INVESTERING and cat.get(k.account_id) is None \
            else cat.get(k.account_id)
        regels.append(dict(
            prognose_id=p.id, datum=k.datum, bankrekening_id=bankrekening_voor(opad.get(k.org_unit_id), banken),
            account_id=k.account_id, org_unit_id=k.org_unit_id, kostendrager_value_id=k.kostendrager_value_id,
            subsidie_value_id=k.subsidie_value_id, kasstroomcategorie_id=categorie, bedrag=k.bedrag,
            herkomst=k.herkomst, herkomst_id=k.herkomst_id, patroon_id=k.patroon_id, toewijzing_id=k.toewijzing_id,
            periode_jaar=k.periode[0] if k.periode else None, periode_maand=k.periode[1] if k.periode else None))
    if regels:
        db.execute(KasstroomRegel.__table__.insert(), regels)
    p.meldingen = [_melding_dict(m) for m in res.meldingen + cat_meld]
    p.netting = {"begroot": float(netto.begroot), "opgemaakt": {k: float(v) for k, v in netto.opgemaakt.items()},
                 "vervallen": float(netto.vervallen), "ingehaald": float(netto.ingehaald),
                 "open_posten": len(op_stromen), "open_posten_bedrag": float(sum((k.bedrag for k in op_stromen), Decimal(0))),
                 "verplichtingstermijnen": len(vp_stromen), "realisatie_mutaties": sum(1 for o in opmakers if o.soort == REALISATIE)}
    p.berekend_op = datetime.now(timezone.utc)
    db.flush()
    return {"regels": len(regels), "buiten_venster": buiten, "meldingen": len(p.meldingen), "netting": p.netting}


def saldoverloop(db: Session, p: Liquiditeitsprognose, org_units: set[int] | None = None) -> saldo_engine.Saldoverloop:
    banken = list(db.execute(select(Bankrekening).where(Bankrekening.organization_id == p.organization_id,
                                                        Bankrekening.actief.is_(True))).scalars())
    reks = []
    for b in banken:
        s = db.execute(select(BankSaldo).where(BankSaldo.bankrekening_id == b.id, BankSaldo.datum <= p.peildatum)
                       .order_by(BankSaldo.datum.desc()).limit(1)).scalar()
        reks.append(saldo_engine.Bankrekening(b.id, b.naam, Decimal(s.saldo) if s else None, s.datum if s else None,
                                              Decimal(b.kredietlimiet or 0),
                                              Decimal(b.minimum_saldo) if b.minimum_saldo is not None else None,
                                              b.is_spaarrekening))
    q = select(KasstroomRegel.datum, KasstroomRegel.bedrag, KasstroomRegel.bankrekening_id).where(
        KasstroomRegel.prognose_id == p.id)
    if org_units is not None:
        q = q.where(KasstroomRegel.org_unit_id.in_(org_units))
    stromen = [saldo_engine.Stroom(d, Decimal(b), bid) for d, b, bid in db.execute(q)]
    return saldo_engine.bereken(reks, stromen, p.peildatum, p.horizon_maanden)


def versie_jaren(v: BudgetVersion) -> range:
    return range(v.basisjaar, v.basisjaar + v.horizon_jaren)


def kolommen(p: Liquiditeitsprognose, weken: int = 0) -> list[dict]:
    """Kolommen van de matrix: eerst `weken` weken (ma–zo, de eerste vanaf de dag na de peildatum),
    daarna kalendermaanden (de eerste eventueel deels) tot het einde van de horizon."""
    from datetime import timedelta
    van, tot = venster(p)
    uit: list[dict] = []
    d = van + timedelta(days=1)
    for _ in range(weken):
        if d > tot:
            break
        eind = min(d + timedelta(days=6 - d.weekday()), tot)
        jaar, wk, _ = d.isocalendar()
        uit.append({"key": f"W{jaar}-{wk:02d}", "label": f"wk {wk}", "type": "week", "van": d, "tot": eind})
        d = eind + timedelta(days=1)
    while d <= tot:
        eind = min(maandeinde((d.year, d.month)), tot)
        uit.append({"key": f"{d.year}-{d.month:02d}", "label": None, "type": "maand", "van": d, "tot": eind})
        d = eind + timedelta(days=1)
    if not uit:   # horizon zonder dagen na de peildatum: toon de peildatummaand
        uit.append({"key": f"{van.year}-{van.month:02d}", "label": None, "type": "maand", "van": van, "tot": tot})
    return uit
