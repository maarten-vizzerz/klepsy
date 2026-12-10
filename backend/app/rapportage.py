"""Rapportage (ONTWERP §7.10) en kengetallen: kasstroomoverzicht in jaarverslag-indeling,
kengetallen per prognose, vergelijking van twee prognoses en de Excel-export."""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import prognose
from .engines import kengetallen as kg
from .enums import AccountType, Herkomst
from .models import (
    Account, AccountGroup, BalanceEntry, BudgetAmount, BudgetLine, Kasstroomcategorie, KasstroomRegel,
    KengetalParameter, Liquiditeitsprognose, OrgUnit,
)

D0 = Decimal(0)


# --------------------------------------------------------------------------- #
# Kasstroomoverzicht
# --------------------------------------------------------------------------- #
def categorie_boom(db: Session, org_id: int) -> list[dict]:
    """[{id, code, naam, kinderen: [...]}] in sorteervolgorde; plus 'niet ingedeeld' (id None)."""
    cats = list(db.execute(select(Kasstroomcategorie).where(Kasstroomcategorie.organization_id == org_id)
                           .order_by(Kasstroomcategorie.sort_order, Kasstroomcategorie.id)).scalars())
    boom = [{"id": c.id, "code": c.code, "naam": c.naam,
             "kinderen": [{"id": k.id, "code": k.code, "naam": k.naam} for k in cats if k.parent_id == c.id]}
            for c in cats if c.parent_id is None]
    boom.append({"id": None, "code": "NIET_INGEDEELD", "naam": "Niet ingedeeld", "kinderen": []})
    return boom


def overzicht(db: Session, p: Liquiditeitsprognose, per: str = "jaar", org_units: set[int] | None = None) -> dict:
    """Kasstroomoverzicht (directe methode): categorie × periode ('jaar' of 'maand'), met
    beginsaldo, mutatie en eindsaldo liquide middelen (totaal, incl. spaarrekeningen)."""
    sleutel = (func.extract("year", KasstroomRegel.datum),) if per == "jaar" else \
        (func.extract("year", KasstroomRegel.datum), func.extract("month", KasstroomRegel.datum))
    q = (select(KasstroomRegel.kasstroomcategorie_id, *sleutel, func.sum(KasstroomRegel.bedrag))
         .where(KasstroomRegel.prognose_id == p.id).group_by(KasstroomRegel.kasstroomcategorie_id, *sleutel))
    if org_units is not None:
        q = q.where(KasstroomRegel.org_unit_id.in_(org_units))
    waarden: dict[int | None, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: D0))
    perioden: set[str] = set()
    for row in db.execute(q):
        cat, som = row[0], Decimal(row[-1])
        k = f"{int(row[1])}" if per == "jaar" else f"{int(row[1])}-{int(row[2]):02d}"
        waarden[cat][k] += som
        perioden.add(k)
    kols = sorted(perioden)
    boom = categorie_boom(db, p.organization_id)
    rijen = []
    for c in boom:
        ids = [c["id"]] + [k["id"] for k in c["kinderen"]]
        if not any(i in waarden for i in ids):
            continue
        kinderen = [{"naam": k["naam"], "waarden": {x: float(waarden[k["id"]].get(x, D0)) for x in kols}}
                    for k in c["kinderen"] if k["id"] in waarden]
        if c["id"] in waarden and kinderen:   # direct op de ouder geboekt
            kinderen.append({"naam": f"Overig {c['naam'].lower()}", "waarden": {x: float(waarden[c["id"]][x]) for x in kols}})
        totaal = {x: float(sum((waarden[i].get(x, D0) for i in ids if i in waarden), D0)) for x in kols}
        rijen.append({"naam": c["naam"], "code": c["code"], "kinderen": kinderen, "totaal": totaal})
    v = prognose.saldoverloop(db, p, org_units)
    eind_per: dict[str, Decimal] = {}
    for m in v.maanden:
        k = f"{m.periode[0]}" if per == "jaar" else f"{m.periode[0]}-{m.periode[1]:02d}"
        eind_per[k] = m.saldo_eind
    mutatie = {x: float(sum((waarden[c].get(x, D0) for c in waarden), D0)) for x in kols}
    begin, b = {}, v.beginsaldo
    for x in kols:
        begin[x] = float(b)
        b = b + Decimal(str(mutatie[x]))
    return {"per": per, "perioden": kols, "rijen": rijen, "mutatie": mutatie, "begin": begin,
            "eind": {x: float(eind_per.get(x, D0)) for x in kols}, "beginsaldo": float(v.beginsaldo)}


# --------------------------------------------------------------------------- #
# Kengetallen
# --------------------------------------------------------------------------- #
def parameters(db: Session, org_id: int) -> dict[str, Decimal]:
    eigen = {r.code: Decimal(r.waarde) for r in db.execute(select(KengetalParameter).where(
        KengetalParameter.organization_id == org_id)).scalars()}
    return kg.standaard_parameters() | eigen


def balans(db: Session, org_id: int, tot_jaar: int) -> kg.Balans | None:
    """Beginbalans van het laatste jaar ≤ tot_jaar (balance_entry.is_beginbalans, D = +)."""
    jaar = db.execute(select(func.max(BalanceEntry.jaar)).where(BalanceEntry.organization_id == org_id,
                                                               BalanceEntry.is_beginbalans.is_(True),
                                                               BalanceEntry.jaar <= tot_jaar)).scalar()
    if jaar is None:
        return None
    groepen = {g.id: g for g in db.execute(select(AccountGroup).where(AccountGroup.organization_id == org_id)).scalars()}
    gpad = prognose.groep_paden(db, org_id)
    rows = db.execute(select(Account, func.sum(BalanceEntry.bedrag)).join(BalanceEntry, BalanceEntry.account_id == Account.id)
                      .where(BalanceEntry.organization_id == org_id, BalanceEntry.jaar == jaar,
                             BalanceEntry.is_beginbalans.is_(True)).group_by(Account.id)).all()
    saldi = []
    for a, som in rows:
        pad = ">".join((groepen[g].efj_code or groepen[g].code or "") for g in gpad.get(a.group_id, ()) if g in groepen) \
            if a.group_id else ""
        saldi.append((pad, a.type.value, a.soort.value == "INVESTERINGEN", Decimal(som)))
    return kg.balans_uit_rekeningen(jaar, saldi)


def totale_baten(db: Session, p: Liquiditeitsprognose) -> Decimal:
    jaar = (p.peildatum + timedelta(days=1)).year
    som = db.execute(select(func.sum(BudgetAmount.bedrag)).join(BudgetLine, BudgetLine.id == BudgetAmount.line_id)
                     .join(Account, Account.id == BudgetLine.account_id)
                     .where(BudgetLine.version_id == p.budget_version_id, BudgetAmount.jaar == jaar,
                            Account.type == AccountType.OPBRENGSTEN)).scalar()
    return Decimal(som or 0)


def kengetallen_voor(db: Session, p: Liquiditeitsprognose) -> dict:
    # beginbalans per 1 januari na de peildatum (peildatum 31-12-2026 -> beginbalans 2027)
    b = balans(db, p.organization_id, (p.peildatum + timedelta(days=1)).year)
    if b is None:
        return {"balans": None, "melding": "Geen beginbalans geïmporteerd; kengetallen niet te berekenen."}
    v = prognose.saldoverloop(db, p)
    reeks = [(m.periode, m.saldo_eind) for m in v.maanden]
    baten = totale_baten(db, p)
    k = kg.bereken(b, baten, reeks, parameters(db, p.organization_id))
    f = lambda x: float(x) if x is not None else None  # noqa: E731
    return {
        "balans": {"jaar": b.datum_jaar, "vlottende_activa_excl_liquide": f(b.vlottende_activa_excl_liquide),
                   "liquide_middelen": f(b.liquide_middelen), "kortlopende_schulden": f(b.kortlopende_schulden),
                   "eigen_vermogen": f(b.eigen_vermogen), "voorzieningen": f(b.voorzieningen),
                   "totaal_vermogen": f(b.totaal_vermogen), "aanschafwaarde_gebouwen": f(b.aanschafwaarde_gebouwen),
                   "boekwaarde_overige_mva": f(b.boekwaarde_overige_mva)},
        "totale_baten": f(baten),
        "current_ratio": f(k.current_ratio),
        "current_ratio_reeks": [{"periode": f"{per[0]}-{per[1]:02d}", "waarde": f(w)} for per, w in k.current_ratio_reeks],
        "laagste_current_ratio": {"periode": f"{k.laagste_current_ratio[0][0]}-{k.laagste_current_ratio[0][1]:02d}",
                                  "waarde": f(k.laagste_current_ratio[1])} if k.laagste_current_ratio else None,
        "solvabiliteit2": f(k.solvabiliteit2), "normatief_ev": f(k.normatief_ev), "publiek_ev": f(k.publiek_ev),
        "bovenmatig": f(k.bovenmatig),
        "signalen": [{"code": s.code, "tekst": s.tekst} for s in k.signalen],
        "parameters": {c: f(w) for c, w in k.parameters.items()},
    }


# --------------------------------------------------------------------------- #
# Vergelijking
# --------------------------------------------------------------------------- #
def vergelijk(db: Session, a: Liquiditeitsprognose, b: Liquiditeitsprognose, org_units: set[int] | None = None) -> dict:
    """Afwijkingsanalyse per categorie en per herkomst (over de gezamenlijke maanden), plus de
    saldoreeksen van beide."""
    def per(p, veld):
        q = (select(veld, func.extract("year", KasstroomRegel.datum), func.extract("month", KasstroomRegel.datum),
                    func.sum(KasstroomRegel.bedrag)).where(KasstroomRegel.prognose_id == p.id)
             .group_by(veld, func.extract("year", KasstroomRegel.datum), func.extract("month", KasstroomRegel.datum)))
        if org_units is not None:
            q = q.where(KasstroomRegel.org_unit_id.in_(org_units))
        uit: dict = defaultdict(lambda: defaultdict(lambda: D0))
        for k, j, m, s in db.execute(q):
            uit[k.value if isinstance(k, Herkomst) else k][f"{int(j)}-{int(m):02d}"] += Decimal(s)
        return uit

    namen = {c.id: c.naam for c in db.execute(select(Kasstroomcategorie).where(
        Kasstroomcategorie.organization_id == a.organization_id)).scalars()}
    resultaat = {}
    for naam, veld, labels in (("categorieen", KasstroomRegel.kasstroomcategorie_id, namen),
                               ("herkomsten", KasstroomRegel.herkomst, None)):
        pa, pb = per(a, veld), per(b, veld)
        maanden = sorted({mm for d_ in (pa, pb) for v in d_.values() for mm in v})
        rijen = []
        for k in sorted(set(pa) | set(pb), key=lambda x: (x is None, str(x))):
            ta, tb = sum(pa[k].values(), D0), sum(pb[k].values(), D0)
            rijen.append({"sleutel": k, "naam": (labels.get(k, "Niet ingedeeld") if labels is not None else str(k).lower()),
                          "a": float(ta), "b": float(tb), "verschil": float(tb - ta),
                          "per_maand": {mm: float(pb[k].get(mm, D0) - pa[k].get(mm, D0)) for mm in maanden}})
        rijen.sort(key=lambda r: -abs(r["verschil"]))
        resultaat[naam] = rijen
    va, vb = prognose.saldoverloop(db, a, org_units), prognose.saldoverloop(db, b, org_units)
    reeks = lambda v: [{"periode": f"{m.periode[0]}-{m.periode[1]:02d}", "beschikbaar": float(m.beschikbaar_eind)}  # noqa: E731
                       for m in v.maanden]
    return {**resultaat, "saldo_a": reeks(va), "saldo_b": reeks(vb),
            "laagste_a": {"datum": va.laagste[0].isoformat(), "saldo": float(va.laagste[1])},
            "laagste_b": {"datum": vb.laagste[0].isoformat(), "saldo": float(vb.laagste[1])}}


# --------------------------------------------------------------------------- #
# Excel-export
# --------------------------------------------------------------------------- #
def excel(db: Session, p: Liquiditeitsprognose) -> bytes:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    vet, kop = Font(bold=True), PatternFill("solid", fgColor="EEF3FF")
    geld = '#,##0;[Red]-#,##0'

    def blad_overzicht(ws, ov, titel):
        ws.append([titel])
        ws["A1"].font = Font(bold=True, size=13)
        ws.append([f"{p.naam} · peildatum {p.peildatum:%d-%m-%Y} · status {p.status.value.lower()}"])
        ws.append([])
        ws.append(["€"] + ov["perioden"])
        for c in ws[ws.max_row]:
            c.font, c.fill = vet, kop
        ws.append(["Liquide middelen begin"] + [ov["begin"][x] for x in ov["perioden"]])
        for r in ov["rijen"]:
            for k in r["kinderen"]:
                ws.append(["   " + k["naam"]] + [k["waarden"][x] for x in ov["perioden"]])
            ws.append([r["naam"]] + [r["totaal"][x] for x in ov["perioden"]])
            for c in ws[ws.max_row]:
                c.font = vet
        ws.append(["Mutatie liquide middelen"] + [ov["mutatie"][x] for x in ov["perioden"]])
        ws.append(["Liquide middelen eind"] + [ov["eind"][x] for x in ov["perioden"]])
        for c in ws[ws.max_row]:
            c.font = vet
        ws.column_dimensions["A"].width = 46
        for i in range(2, len(ov["perioden"]) + 2):
            ws.column_dimensions[get_column_letter(i)].width = 14
            for row in ws.iter_rows(min_row=5, min_col=i, max_col=i):
                for c in row:
                    c.number_format = geld
        ws.freeze_panes = "B5"

    blad_overzicht(wb.active, overzicht(db, p, "jaar"), "Kasstroomoverzicht per jaar (directe methode)")
    wb.active.title = "Per jaar"
    blad_overzicht(wb.create_sheet("Per maand"), overzicht(db, p, "maand"), "Kasstroomoverzicht per maand")

    ws = wb.create_sheet("Saldoverloop")
    v = prognose.saldoverloop(db, p)
    ws.append(["Maand", "Ontvangsten", "Uitgaven", "Eindsaldo totaal", "Eind direct beschikbaar", "Laagste in maand"])
    for c in ws[1]:
        c.font, c.fill = vet, kop
    for m in v.maanden:
        ws.append([f"{m.periode[0]}-{m.periode[1]:02d}", m.ontvangsten, m.uitgaven, m.saldo_eind, m.beschikbaar_eind,
                   m.laagste_beschikbaar])
    for col in "BCDEF":
        ws.column_dimensions[col].width = 18
        for c in ws[col][1:]:
            c.number_format = geld

    ws = wb.create_sheet("Detail")
    accounts = {a.id: a for a in db.execute(select(Account).where(Account.organization_id == p.organization_id)).scalars()}
    units = {u.id: u for u in db.execute(select(OrgUnit).where(OrgUnit.organization_id == p.organization_id)).scalars()}
    ws.append(["Datum", "Bedrag", "Herkomst", "Herkomst-id", "Rekening", "Omschrijving", "Kostenplaats", "Periode"])
    for c in ws[1]:
        c.font, c.fill = vet, kop
    for r in db.execute(select(KasstroomRegel).where(KasstroomRegel.prognose_id == p.id)
                        .order_by(KasstroomRegel.datum, KasstroomRegel.id)).scalars():
        a, u = accounts.get(r.account_id), units.get(r.org_unit_id)
        ws.append([r.datum, Decimal(r.bedrag), r.herkomst.value, r.herkomst_id, a.nummer if a else None,
                   a.omschrijving if a else None, (u.code or u.naam) if u else None,
                   f"{r.periode_jaar}-{r.periode_maand:02d}" if r.periode_jaar else None])
    for c in ws["B"][1:]:
        c.number_format = geld
    for c in ws["A"][1:]:
        c.number_format = "dd-mm-yyyy"
        c.alignment = Alignment(horizontal="left")
    for col, w in zip("ABCDEFGH", (12, 14, 14, 12, 12, 40, 24, 10)):
        ws.column_dimensions[col].width = w
    ws.auto_filter.ref = ws.dimensions
    ws.freeze_panes = "A2"

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
