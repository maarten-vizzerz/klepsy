"""Fictieve VO-demodataset: een bestuur met 7 scholen voor voortgezet onderwijs. Alle namen,
bedragen, BRIN-codes en relaties zijn VERZONNEN. Er zijn geen bronbestanden nodig: het
rekeningschema en de organisatieboom worden hier opgebouwd en via dezelfde importers
ingelezen als Futuro's Excel-bestanden.

Omvang en beeld (handgerekend, afgerond):
- Totale baten 2027 ≈ € 77,8 mln (rijksbijdrage ≈ € 73,4 mln), lasten ≈ € 78,8 mln,
  dus een tekort van ≈ € 1 mln. In 2028 lopen de lasten harder op (cao +3 %) dan de baten (+2,5 %).
- Liquide middelen 31-12-2026 € 6,05 mln, kredietfaciliteit € 6 mln (rekening-courant).
- Kasstroom per jaar ≈ tekort + afschrijvingen/dotaties (niet-kas) − investeringen (3,6 mln in
  2027, 5,1 mln in 2028 door een uitbreiding): het saldo zakt van 6,05 naar ≈ 4,6 mln eind 2027
  en ≈ 2,7 mln eind 2028, met dalen in mei (vakantiegeld), augustus (investeringen) en december
  (eindejaarsuitkering). In 2028 zakt het saldo onder het minimumsaldo van € 3 mln.
- Beginbalans 1-1-2027: current ratio (2,37 + 6,05) / 12,38 = 0,68;
  solvabiliteit 2 (14,24 + 1,40) / 28,02 = 0,56.
"""
from __future__ import annotations

import io
from datetime import date, timedelta
from decimal import Decimal

import openpyxl
from openpyxl.styles import Font
from sqlalchemy import select
from sqlalchemy.orm import Session

from .engines.geld import verdeel
from .enums import InvestmentStatus, OpenPostSoort, SaldoBron, ScenarioMutatieSoort
from .models import (
    Account, AccountGroup, BalanceEntry, Bankrekening, BankSaldo, BudgetAmount, BudgetLine, BudgetLineKenmerk,
    BudgetVersion, Investment, InvestmentCategory, Kasstroompatroon, Liquiditeitsprognose, OpenPost, Organization,
    OrgUnit, Scenario, ScenarioMutatie, Verplichting,
)

BESTUUR = "Stichting VO Lindewaard (fictief)"
JAAR = 2027
PEILDATUM = date(JAAR - 1, 12, 31)
IBAN = "NL91ABNA0417164300"           # bekend voorbeeld-IBAN, geen echte rekening

# --------------------------------------------------------------------------- #
# Rekeningschema (EFJ-indeling, eigen nummering)
# (nummer, omschrijving, type, investering, (hoofd, naam), (sub, naam), (verdichting, naam))
# --------------------------------------------------------------------------- #
MVA = ("1.2", "Materiële vaste activa")
VORD = ("1.5", "Vorderingen")
LIQ = ("1.7", "Liquide middelen")
EV = ("2.1", "Eigen vermogen")
VZ = ("2.2", "Voorzieningen")
KS = ("2.4", "Kortlopende schulden")
RB = ("3.1", "Rijksbijdragen")
OO = ("3.2", "Overige overheidsbijdragen en -subsidies")
OB = ("3.5", "Overige baten")
PL = ("4.1", "Personeelslasten")
AF = ("4.2", "Afschrijvingen")
HV = ("4.3", "Huisvestingslasten")
OL = ("4.4", "Overige lasten")

REKENINGEN = [
    ("02100", "Gebouwen en terreinen — aanschafwaarde", "Activa", True, MVA, ("1.2.1", "Gebouwen en terreinen"), None),
    ("02110", "Gebouwen en terreinen — cumulatieve afschrijving", "Activa", False, MVA, ("1.2.1", "Gebouwen en terreinen"), None),
    ("02200", "Inventaris en apparatuur — aanschafwaarde", "Activa", True, MVA, ("1.2.2", "Inventaris en apparatuur"), None),
    ("02210", "Inventaris en apparatuur — cumulatieve afschrijving", "Activa", False, MVA, ("1.2.2", "Inventaris en apparatuur"), None),
    ("02300", "ICT-apparatuur — aanschafwaarde", "Activa", True, MVA, ("1.2.3", "Overige materiële vaste activa"), None),
    ("02310", "ICT-apparatuur — cumulatieve afschrijving", "Activa", False, MVA, ("1.2.3", "Overige materiële vaste activa"), None),
    ("13000", "Debiteuren", "Activa", False, VORD, ("1.5.1", "Debiteuren"), None),
    ("13100", "Vordering OCW", "Activa", False, VORD, ("1.5.2", "OCW"), None),
    ("13900", "Overlopende activa", "Activa", False, VORD, ("1.5.8", "Overlopende activa"), None),
    ("11000", "Bank / rekening-courant", "Activa", False, LIQ, None, None),
    ("05000", "Algemene reserve", "Passiva", False, EV, ("2.1.1", "Algemene reserve"), None),
    ("06100", "Voorziening jubilea", "Passiva", False, VZ, ("2.2.1", "Personeelsvoorzieningen"), None),
    ("06200", "Voorziening duurzame inzetbaarheid", "Passiva", False, VZ, ("2.2.1", "Personeelsvoorzieningen"), None),
    ("16000", "Crediteuren", "Passiva", False, KS, ("2.4.8", "Crediteuren"), None),
    ("16100", "Loonheffing en premies", "Passiva", False, KS, ("2.4.10", "Belastingen en premies sociale verzekeringen"), None),
    ("16200", "Pensioenpremies", "Passiva", False, KS, ("2.4.12", "Pensioenpremies"), None),
    ("16300", "Reservering vakantiegeld", "Passiva", False, KS, ("2.4.17", "Vakantiegeld en -dagen"), None),
    ("16900", "Overlopende passiva", "Passiva", False, KS, ("2.4.19", "Overlopende passiva"), None),
    ("80000", "Rijksbijdrage OCW lumpsum", "Opbrengsten", False, RB, ("3.1.1", "Rijksbijdrage OCW"), None),
    ("80200", "Overige subsidies OCW", "Opbrengsten", False, RB, ("3.1.2", "Overige subsidies OCW"), None),
    ("82000", "Gemeentelijke bijdragen", "Opbrengsten", False, OO, ("3.2.2", "Gemeentelijke bijdragen en subsidies"), None),
    ("85100", "Verhuur", "Opbrengsten", False, OB, ("3.5.1", "Verhuur"), None),
    ("85500", "Ouderbijdragen", "Opbrengsten", False, OB, ("3.5.5", "Ouderbijdragen"), None),
    ("85600", "Overige baten", "Opbrengsten", False, OB, ("3.5.6", "Overige"), None),
    ("40000", "Lonen en salarissen", "Kosten", False, PL, ("4.1.1", "Lonen en salarissen"), None),
    ("41210", "Dotatie voorziening jubilea", "Kosten", False, PL, ("4.1.2", "Overige personele lasten"), ("4.1.2.1", "Dotaties personele voorzieningen")),
    ("41220", "Personeel niet in loondienst", "Kosten", False, PL, ("4.1.2", "Overige personele lasten"), ("4.1.2.2", "Personeel niet in loondienst")),
    ("41230", "Scholing en overige personele lasten", "Kosten", False, PL, ("4.1.2", "Overige personele lasten"), ("4.1.2.3", "Overig")),
    ("42100", "Afschrijving gebouwen", "Kosten", False, AF, ("4.2.1", "Afschrijvingen gebouwen"), None),
    ("42200", "Afschrijving inventaris en ICT", "Kosten", False, AF, ("4.2.2", "Afschrijvingen inventaris en ICT"), None),
    ("43100", "Huur", "Kosten", False, HV, ("4.3.1", "Huur"), None),
    ("43300", "Klein onderhoud", "Kosten", False, HV, ("4.3.3", "Onderhoud"), None),
    ("43400", "Energie en water", "Kosten", False, HV, ("4.3.4", "Energie en water"), None),
    ("43500", "Schoonmaak", "Kosten", False, HV, ("4.3.5", "Schoonmaakkosten"), None),
    ("44100", "Administratie en beheer", "Kosten", False, OL, ("4.4.1", "Administratie- en beheerslasten"), None),
    ("44200", "Leermiddelen", "Kosten", False, OL, ("4.4.2", "Inventaris, apparatuur en leermiddelen"), None),
    ("44300", "ICT-licenties en diensten", "Kosten", False, OL, ("4.4.3", "ICT"), None),
    ("44500", "Overige lasten", "Kosten", False, OL, ("4.4.5", "Overige"), None),
]

# --------------------------------------------------------------------------- #
# Organisatie: (school, BRIN (fictief), leerlingen, rijksbijdrage per leerling)
# Per school twee kostenplaatsen: x100 Onderwijs, x200 Facilitair en gebouw.
# --------------------------------------------------------------------------- #
SCHOLEN = [
    ("Lindewaard Lyceum", "99ZA", 1650, 9600),
    ("Vlietcollege", "99ZB", 1150, 10000),
    ("Scholengemeenschap De Brede Dijk", "99ZC", 1450, 10300),
    ("Kadecollege vmbo", "99ZD", 800, 12400),
    ("Stedelijk Gymnasium Lindewaard", "99ZE", 720, 9500),
    ("Praktijkschool De Werf", "99ZF", 230, 16500),
    ("Polderhof College", "99ZG", 1000, 10600),
]

# Begrotingsregels per school als aandeel van de rijksbijdrage R (lasten negatief):
# (kostenplaats 1=onderwijs/2=facilitair, rekening, looncomponent, aandeel, groei 2028)
LOON = Decimal("0.5665")              # bruto als aandeel van R
SCHOOLREGELS = [
    (1, "80000", None, Decimal("1"), Decimal("1.025")),
    (1, "80200", None, Decimal("0.016"), Decimal("1.025")),
    (1, "85500", None, Decimal("0.014"), Decimal("1.025")),
    (1, "85600", None, Decimal("0.016"), Decimal("1.025")),
    (2, "85100", None, Decimal("0.005"), Decimal("1.025")),
    (2, "82000", None, Decimal("0.008"), Decimal("1.025")),
    (1, "40000", "BRUTO", -LOON, Decimal("1.03")),
    (1, "40000", "VAK", -LOON * Decimal("0.08"), Decimal("1.03")),      # 8 % van bruto
    (1, "40000", "EJU", -LOON * Decimal("0.0833"), Decimal("1.03")),    # 8,33 % van bruto
    (1, "40000", "PENS", -LOON * Decimal("0.19"), Decimal("1.03")),     # 19 % van bruto
    (1, "40000", "SOC", -LOON * Decimal("0.11"), Decimal("1.03")),      # 11 % van bruto
    (1, "41220", None, Decimal("-0.019"), Decimal("1.025")),
    (1, "41230", None, Decimal("-0.014"), Decimal("1.025")),
    (1, "44200", None, Decimal("-0.031"), Decimal("1.025")),
    (1, "44500", None, Decimal("-0.008"), Decimal("1.025")),
    (2, "43100", None, Decimal("-0.005"), Decimal("1.025")),
    (2, "43300", None, Decimal("-0.012"), Decimal("1.025")),
    (2, "43400", None, Decimal("-0.022"), Decimal("1.025")),
    (2, "43500", None, Decimal("-0.020"), Decimal("1.025")),
    (2, "42100", None, Decimal("-0.015"), Decimal("1.03")),
    (2, "42200", None, Decimal("-0.025"), Decimal("1.03")),
]
# Bestuursbureau (9000) en centrale ICT (9100): vaste bedragen
BB_BRUTO = Decimal("1650000")
CENTRAAL = [
    ("9000", "40000", "BRUTO", -BB_BRUTO, Decimal("1.03")),
    ("9000", "40000", "VAK", -BB_BRUTO * Decimal("0.08"), Decimal("1.03")),
    ("9000", "40000", "EJU", -BB_BRUTO * Decimal("0.0833"), Decimal("1.03")),
    ("9000", "40000", "PENS", -BB_BRUTO * Decimal("0.19"), Decimal("1.03")),
    ("9000", "40000", "SOC", -BB_BRUTO * Decimal("0.11"), Decimal("1.03")),
    ("9000", "41230", None, Decimal("-140000"), Decimal("1.025")),
    ("9000", "41210", None, Decimal("-150000"), Decimal("1.025")),
    ("9000", "44100", None, Decimal("-1500000"), Decimal("1.025")),
    ("9100", "44300", None, Decimal("-1400000"), Decimal("1.025")),
]

# Investeringen: (categorie, omschrijving, jaar, maand, bedrag) — 2027: 3,6 mln, 2028: 5,1 mln
CATEGORIEEN = [
    ("GEB", "Gebouwen — verduurzaming en groot onderhoud (componenten)", 360, "02100", "02110", "42100"),
    ("INV", "Inventaris en meubilair", 180, "02200", "02210", "42200"),
    ("ICT", "ICT-apparatuur", 48, "02300", "02310", "42200"),
]
INVESTERINGEN = [
    ("GEB", "Verduurzaming Vlietcollege (zonnepanelen, LED)", JAAR, 7, Decimal("900000")),
    ("GEB", "Groot onderhoud dak De Brede Dijk", JAAR, 8, Decimal("800000")),
    ("INV", "Meubilair lokalen Lindewaard Lyceum", JAAR, 7, Decimal("700000")),
    ("ICT", "Laptops docenten en leerlingen (vervanging)", JAAR, 8, Decimal("1200000")),
    ("GEB", "Verduurzaming Polderhof College (ventilatie)", JAAR + 1, 7, Decimal("1100000")),
    ("GEB", "Groot onderhoud gevel Kadecollege", JAAR + 1, 8, Decimal("800000")),
    ("INV", "Praktijklokalen Kadecollege", JAAR + 1, 7, Decimal("600000")),
    ("ICT", "Laptops leerlingen (vervanging)", JAAR + 1, 8, Decimal("1100000")),
    ("GEB", "Uitbreiding praktijkvleugel Kadecollege (eerste termijn)", JAAR + 1, 10, Decimal("1500000")),
]

# Beginbalans 1-1-2027 (debet +, credit −); de algemene reserve sluit
BEGINBALANS = [
    ("02100", "18000000"), ("02110", "-6400000"), ("02200", "12500000"), ("02210", "-7100000"),
    ("02300", "6200000"), ("02310", "-3600000"),
    ("13000", "420000"), ("13100", "1350000"), ("13900", "600000"),
    ("11000", "6050000"),
    ("06100", "-780000"), ("06200", "-620000"),
    ("16000", "-2450000"), ("16100", "-1950000"), ("16200", "-620000"), ("16300", "-2150000"), ("16900", "-5210000"),
]


def rekeningschema_xlsx() -> bytes:
    """In het formaat van Futuro's 'Rekeningschema met EFJ coderingen.xlsx'."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["EFJ coderingen (fictief demo-schema)"])
    ws.append([])
    ws.append([])
    ws.append(["Rekeningnummer", "Omschrijving", "Type rekening", "Rekeningsoort", "BTW toestaan",
               "Hoofdverdichting EFJ", "Hoofdverdichting", "Subverdichting", "Subverdichting", "Verdichting",
               "Verdichting", "Specificatie", "Specificatie"] + [None] * 8 + ["D/C-boeking code"])
    for nr, oms, typ, inv, h, s, v in REKENINGEN:
        s, v = s or (None, None), v or (None, None)
        dc = "D" if typ in ("Activa", "Kosten") else "C"
        ws.append([nr, oms, typ, "Investeringen" if inv else "Overige", 0, *h, *s, *v, None, None] + [None] * 8 + [dc])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def organisatie_xlsx() -> bytes:
    """In het formaat van Futuro's 'Organisatiestructuur.xlsx'."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Bestuur", "Sector", "Groep", "BRIN", "Sector2", "Kostenplaats"])
    for i, (naam, brin, _, _) in enumerate(SCHOLEN, start=1):
        ws.append([BESTUUR if i == 1 else None, "VO" if i == 1 else None, naam, brin, None, f"{i}100 {naam} — onderwijs"])
        ws.append([None, None, None, None, None, f"{i}200 {naam} — facilitair en gebouw"])
    ws.append([None, None, "Bestuursbureau", "nvt", None, "9000 Bestuursbureau"])
    ws.append([None, None, None, None, None, "9100 Centrale ICT en dienstverlening"])
    ws.append([None, None, None, None, None, "9900 Afgestoten locatie (niet begroten)"])
    ws.cell(ws.max_row, 6).font = Font(color="FFFF0000")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def demo(db: Session, org: Organization) -> str:
    from .importers.stamdata import importeer_organisatie, importeer_rekeningschema
    from .inrichting import standaard_toewijzingen
    from .prognose import bereken

    res = importeer_rekeningschema(db, org.id, rekeningschema_xlsx())
    standaard_toewijzingen(db, org.id, res["schema_id"])
    importeer_organisatie(db, org.id, organisatie_xlsx())

    rek = {a.nummer: a for a in db.execute(select(Account).where(Account.organization_id == org.id)).scalars()}
    kp = {u.code: u for u in db.execute(select(OrgUnit).where(OrgUnit.organization_id == org.id,
                                                               OrgUnit.code.is_not(None))).scalars()}
    root = db.execute(select(OrgUnit).where(OrgUnit.organization_id == org.id, OrgUnit.parent_id.is_(None))).scalar()

    v = BudgetVersion(organization_id=org.id, naam=f"Meerjarenbegroting {JAAR}–{JAAR + 1}", basisjaar=JAAR,
                      horizon_jaren=2)
    db.add(v)
    db.flush()

    regels: list[tuple[str, str, str | None, Decimal, Decimal]] = []
    for i, (_, _, leerlingen, per_leerling) in enumerate(SCHOLEN, start=1):
        r = Decimal(leerlingen * per_leerling)
        regels += [(f"{i}{k}00", nr, lc, (r * aandeel).quantize(Decimal(1)), groei)
                   for k, nr, lc, aandeel, groei in SCHOOLREGELS]
    regels += [(c, nr, lc, b.quantize(Decimal(1)), g) for c, nr, lc, b, g in CENTRAAL]

    bedragen = []
    for code, nr, lc, jaarbedrag, groei in regels:
        line = BudgetLine(version_id=v.id, org_unit_id=kp[code].id, account_id=rek[nr].id, bron="demo")
        db.add(line)
        db.flush()
        if lc:
            db.add(BudgetLineKenmerk(budget_line_id=line.id, looncomponent_code=lc))
        for jaar, factor in ((JAAR, Decimal(1)), (JAAR + 1, groei)):
            for m, b in zip(range(1, 13), verdeel((jaarbedrag * factor).quantize(Decimal(1)), [1] * 12)):
                bedragen.append({"line_id": line.id, "jaar": jaar, "maand": m, "bedrag": b})
    db.execute(BudgetAmount.__table__.insert(), bedragen)

    cats = {}
    for code, naam, termijn, act, cum, last in CATEGORIEEN:
        c = InvestmentCategory(organization_id=org.id, code=code, naam=naam, afschrijvingstermijn_maanden=termijn,
                               activa_account_id=rek[act].id, cum_afschrijving_account_id=rek[cum].id,
                               afschrijvingslast_account_id=rek[last].id)
        db.add(c)
        db.flush()
        cats[code] = c.id
    for code, oms, jaar, maand, bedrag in INVESTERINGEN:
        db.add(Investment(organization_id=org.id, org_unit_id=root.id, category_id=cats[code], version_id=v.id,
                          omschrijving=oms, bedrag=bedrag, aanschaf_jaar=jaar, aanschaf_maand=maand,
                          status=InvestmentStatus.GOEDGEKEURD))

    bank = Bankrekening(organization_id=org.id, iban=IBAN, naam="Betaalrekening met rekening-courant (demo)",
                        org_unit_id=root.id, account_id=rek["11000"].id, kredietlimiet=Decimal("6000000"),
                        minimum_saldo=Decimal("3000000"))
    db.add(bank)
    db.flush()
    db.add(BankSaldo(bankrekening_id=bank.id, datum=PEILDATUM, saldo=Decimal("6050000"), bron=SaldoBron.HANDMATIG))

    posten = [(rek[nr].id, Decimal(b)) for nr, b in BEGINBALANS]
    posten.append((rek["05000"].id, -sum(b for _, b in posten)))           # sluitend
    for acc, bedrag in posten:
        db.add(BalanceEntry(organization_id=org.id, account_id=acc, jaar=JAAR, maand=1, bedrag=bedrag,
                            is_beginbalans=True, toelichting="demo-beginbalans (fictief)"))

    _realisatie(db, org, root, rek, kp)
    db.flush()

    p = Liquiditeitsprognose(organization_id=org.id, naam=f"Prognose december {JAAR - 1}", budget_version_id=v.id,
                             peildatum=PEILDATUM, horizon_maanden=25)
    db.add(p)
    db.flush()
    r = bereken(db, p)
    _scenarios(db, org, v, p)
    db.commit()
    return (f"✓ demo: {len(SCHOLEN)} scholen, {len(kp)} kostenplaatsen, {len(bedragen)} begrotingsbedragen, "
            f"{r['regels']} kasstroomregels")


def _realisatie(db: Session, org: Organization, root: OrgUnit, rek: dict, kp: dict) -> None:
    """Open posten per 31-12-2026, een bankafschrift met deels matchbare mutaties en contracten
    (fictieve relaties)."""
    from .importers.bank import Afschrift, BankRegel
    from .realisatie import schrijf_afschriften

    D, C = OpenPostSoort.DEBITEUR, OpenPostSoort.CREDITEUR
    posten = [
        (D, "Gemeente Lindewaard (demo)", "GL-2026-14", date(2027, 1, 20), "185000.00", None, None),
        (D, "Samenwerkingsverband VO (demo)", "SWV-2026-09", date(2027, 1, 31), "142000.00", None, None),
        (D, "Sportvereniging De Vliet (demo)", "VH-2026-41", date(2026, 11, 15), "8400.00", date(2027, 3, 1), None),
        (D, "Ouders klas 2B (demo)", "OB-2026-311", date(2026, 12, 15), "1850.00", None, None),
        (C, "Loonheffing en premies december 2026 (demo)", "LH-2026-12", date(2027, 1, 31), "1080000.00", None, "16100"),
        (C, "Leermiddelen Distributie BV (demo)", "LD-77120", date(2027, 1, 15), "236000.00", None, "44200"),
        (C, "ICT Groep Demo", "ICT-9931", date(2027, 1, 31), "118500.00", None, "44300"),
        (C, "Schoonmaak Demo BV", "SD-2212", date(2026, 12, 20), "124000.00", None, "43500"),
        (C, "Installatiebedrijf Demo", "INS-4410", date(2027, 2, 10), "312000.00", None, "43300"),
    ]
    for soort, naam, nr, verval, bedrag, verwacht, acc in posten:
        db.add(OpenPost(organization_id=org.id, soort=soort, relatie_naam=naam, factuurnummer=nr, vervaldatum=verval,
                        factuurdatum=verval - timedelta(days=30), bedrag_open=Decimal(bedrag), peildatum=PEILDATUM,
                        verwachte_betaaldatum=verwacht, account_id=rek[acc].id if acc else None))
    db.flush()
    regels = [
        BankRegel(date(2026, 12, 28), Decimal("1850.00"), None, "NL02RABO0123456789", "Fam. de Vries", "betaling OB-2026-311", "E2E-1"),
        BankRegel(date(2026, 12, 29), Decimal("-124000.00"), None, "NL20INGB0001234567", "Schoonmaak Demo BV", "factuur SD-2212", "E2E-2"),
        BankRegel(date(2026, 12, 30), Decimal("-4312.40"), None, "NL55ABNA0000000001", "Telecom Demo", "abonnement december", "E2E-3"),
        BankRegel(date(2026, 12, 30), Decimal("-789.00"), None, None, "Webwinkel Demo", "bestelling 4471", "E2E-4"),
        BankRegel(date(2026, 12, 31), Decimal("2650.00"), None, "NL69INGB0123456789", "Onbekende afzender", "terugbetaling", "E2E-5"),
    ]
    schrijf_afschriften(db, org.id, [Afschrift(IBAN, [], regels)], "demo-afschrift.xml")

    energie = db.execute(select(Kasstroompatroon).where(Kasstroompatroon.organization_id == org.id,
                                                        Kasstroompatroon.code == "ENERGIE_VOORSCHOT")).scalar()
    db.add(Verplichting(organization_id=org.id, naam="Energiecontract 2027–2029 (demo)", relatie_naam="Energie Demo",
                        tegenrekening_iban="NL86INGB0002445588", account_id=rek["43400"].id, org_unit_id=root.id,
                        patroon_id=energie.id if energie else None, termijnbedrag=Decimal("125000"),
                        startdatum=date(JAAR, 1, 1), einddatum=date(JAAR + 2, 12, 31),
                        verwacht_jaarbedrag=Decimal("1620000"), indexatie_pct=Decimal("0.03"), indexatiemaand=1))
    db.add(Verplichting(organization_id=org.id, naam="Schoonmaak alle locaties (demo)", relatie_naam="Schoonmaak Demo BV",
                        tegenrekening_iban="NL20INGB0001234567", account_id=rek["43500"].id, org_unit_id=root.id,
                        termijnbedrag=Decimal("124000"), startdatum=date(JAAR - 1, 8, 1), einddatum=None))


def _scenarios(db: Session, org: Organization, v: BudgetVersion, basis: Liquiditeitsprognose) -> None:
    from .prognose import bereken

    def groep(efj: str) -> int | None:
        return db.execute(select(AccountGroup.id).where(AccountGroup.organization_id == org.id,
                                                        AccountGroup.efj_code == efj)).scalar()

    for naam, oms, efj, pct in [
        ("Leerlingendaling −3 %", "Rijksbijdragen −3 % vanaf het schooljaar 2027/28", "3.1", "-0.03"),
        ("Cao-loonsverhoging +2 % extra", "Personeelslasten +2 % vanaf juli 2027 bovenop de begroting", "4.1", "0.02"),
    ]:
        gid = groep(efj)
        if not gid:
            continue
        s = Scenario(organization_id=org.id, naam=naam, omschrijving=oms)
        db.add(s)
        db.flush()
        db.add(ScenarioMutatie(scenario_id=s.id, soort=ScenarioMutatieSoort.PERCENTAGE, account_group_id=gid,
                               vanaf_jaar=JAAR, vanaf_maand=8 if efj == "3.1" else 7, percentage=Decimal(pct)))
        db.flush()
        sp = Liquiditeitsprognose(organization_id=org.id, naam=f"{basis.naam} — {naam.lower()}", budget_version_id=v.id,
                                  peildatum=basis.peildatum, horizon_maanden=basis.horizon_maanden, scenario_id=s.id)
        db.add(sp)
        db.flush()
        bereken(db, sp)
