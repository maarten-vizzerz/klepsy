"""Seed: demo-organisatie, demo-gebruikers, standaard kasstroomcategorieën en de onderwijs-
systeempatronen (ONTWERP §6). Idempotent: draait alleen als er nog geen organisatie is.

Let op: bedragen, percentages en profielen zijn VOORBEELDWAARDEN (instelbaar), niet
autoritatief — het DUO-betaalritme moet per sector/jaar worden ingesteld (open vraag §10.1).
Patroontoewijzingen op EFJ-verdichtingen volgen zodra het rekeningschema is geïmporteerd.

Staan Futuro's bronbestanden in backend/seed_data/ (niet in git: bevat klantdata), dan worden
de org-boom en het EFJ-rekeningschema geïmporteerd en komt er een demobegroting (VOORBEELD-
bedragen), een bankrekening met beginsaldo en een berekende prognose bij.

Gebruik:  PYTHONPATH=. .venv/bin/python -m app.seed
"""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import SessionLocal
from .engines.geld import verdeel
from .enums import Frequentie, OrgLevel, PatroonSoort, Role, SaldoBron, Sector
from .models import (
    Account, AccountGroup, Bankrekening, BankSaldo, BudgetAmount, BudgetLine, BudgetLineKenmerk, BudgetVersion,
    Kasstroomcategorie, Kasstroompatroon, Liquiditeitsprognose, Organization, OrgUnit, User,
)
from .security import hash_password

DEMO_WACHTWOORD = "Welkom2026!"

GEBRUIKERS = [
    ("controller@klepsy.test", "Chris Controller", Role.CONTROLLER),
    ("bestuurder@klepsy.test", "Bo Bestuurder", Role.BESTUURDER),
    ("beheerder@klepsy.test", "Beheer Klepsy", Role.BEHEERDER),
]

# (code, naam, kinderen)
CATEGORIEEN = [
    ("OPERATIONEEL", "Kasstroom uit operationele activiteiten", [
        ("RIJKSBIJDRAGEN", "Rijksbijdragen"),
        ("OVERIGE_OVERHEID", "Overige overheidsbijdragen en -subsidies"),
        ("OVERIGE_BATEN", "Overige baten"),
        ("PERSONEEL", "Personeelslasten"),
        ("HUISVESTING", "Huisvestingslasten"),
        ("OVERIGE_LASTEN", "Overige lasten"),
        ("INTEREST", "Ontvangen en betaalde interest"),
    ]),
    ("INVESTERINGEN", "Kasstroom uit investeringsactiviteiten", []),
    ("FINANCIERING", "Kasstroom uit financieringsactiviteiten", []),
]


def _gelijk_profiel() -> dict[str, str]:
    # 8 × 8,33 % + 4 × 8,34 % = 100,00 % (exact; 1/12 is niet exact als decimaal)
    return {str(m): ("0.0833" if m <= 8 else "0.0834") for m in range(1, 13)}


def _ouderbijdrage_profiel() -> dict[str, str]:
    # piek in september/oktober: 40 % + 30 %, rest 3 % per maand (10 × 3 % = 30 %)
    return {str(m): {9: "0.40", 10: "0.30"}.get(m, "0.03") for m in range(1, 13)}


PATRONEN = [
    dict(code="GELIJK_MAAND", naam="Gelijk aan maandbedrag (maandeinde)", soort=PatroonSoort.GELIJK_MAAND),
    dict(code="RIJKSBIJDRAGE_DUO", naam="Rijksbijdrage OCW — DUO-betaalritme (VOORBEELD: gelijkmatig)",
         soort=PatroonSoort.PROFIEL, maandprofiel=_gelijk_profiel(), betaaldag=20),
    dict(code="BESCHIKKING_KWARTAAL", naam="Overige overheidsbijdragen — per kwartaal",
         soort=PatroonSoort.VAST_TERMIJN, frequentie=Frequentie.KWARTAAL),
    dict(code="OUDERBIJDRAGE", naam="Ouderbijdragen — piek september/oktober (VOORBEELD)",
         soort=PatroonSoort.PROFIEL, maandprofiel=_ouderbijdrage_profiel()),
    dict(code="BRUTOLOON", naam="Brutoloon — 25e van de maand", soort=PatroonSoort.GELIJK_MAAND, betaaldag=25),
    dict(code="VAKANTIEGELD", naam="Vakantiegeld — mei", soort=PatroonSoort.EENMALIG, betaalmaanden=[5],
         betaaldag=25),
    dict(code="EINDEJAARSUITKERING", naam="Eindejaarsuitkering — december", soort=PatroonSoort.EENMALIG,
         betaalmaanden=[12], betaaldag=25),
    dict(code="LOONHEFFING_PREMIES", naam="Loonheffing, sociale premies, ABP — maand erna",
         soort=PatroonSoort.AFGELEID, vertraging_maanden=1),
    dict(code="AFSCHRIJVINGEN", naam="Afschrijvingen — geen kasstroom", soort=PatroonSoort.NIET_KAS),
    dict(code="DOTATIE_VOORZIENING", naam="Dotatie voorzieningen — geen kasstroom", soort=PatroonSoort.NIET_KAS),
    dict(code="ENERGIE_VOORSCHOT", naam="Energie — maandvoorschot + jaarafrekening",
         soort=PatroonSoort.VOORSCHOT_MET_AFREKENING, frequentie=Frequentie.MAAND, betaaldag=1,
         afreken_vertraging_maanden=3),
    dict(code="OVERIGE_LASTEN_30D", naam="Overige lasten — 30 dagen na maandeinde",
         soort=PatroonSoort.GELIJK_MAAND, vertraging_dagen=30),
]


def seed(db: Session) -> bool:
    if db.execute(select(Organization)).first():
        return False
    org = Organization(naam="Stichting Voorbeeldscholen (demo)", sector=Sector.ONDERWIJS)
    db.add(org)
    db.flush()

    for email, naam, role in GEBRUIKERS:
        db.add(User(organization_id=org.id, email=email, naam=naam, role=role,
                    password_hash=hash_password(DEMO_WACHTWOORD)))

    for i, (code, naam, kinderen) in enumerate(CATEGORIEEN):
        ouder = Kasstroomcategorie(organization_id=org.id, code=code, naam=naam, sort_order=i)
        db.add(ouder)
        db.flush()
        for j, (kcode, knaam) in enumerate(kinderen):
            db.add(Kasstroomcategorie(organization_id=org.id, parent_id=ouder.id, code=kcode, naam=knaam,
                                      sort_order=j))

    for p in PATRONEN:
        db.add(Kasstroompatroon(organization_id=org.id, systeem=True, **p))

    db.commit()
    return True


# --------------------------------------------------------------------------- #
# Demo op basis van Futuro's bronbestanden (optioneel)
# --------------------------------------------------------------------------- #
SEED_DIR = Path(__file__).resolve().parent.parent / "seed_data"
ORG_XLSX = SEED_DIR / "Organisatiestructuur.xlsx"
REK_XLSX = SEED_DIR / "Rekeningschema met EFJ coderingen.xlsx"
DEMO_JAAR = 2027

# (efj-verdichting, looncomponent, aandeel van de rijksbijdrage; lasten negatief) — VOORBEELD
DEMO_REGELS = [
    ("3.1.1", None, Decimal("1")),
    ("3.5.5", None, Decimal("0.02")),
    ("4.1.1", "BRUTO", Decimal("-0.60")),
    ("4.1.1", "VAK", Decimal("-0.048")),      # 8 % van bruto
    ("4.1.1", "EJU", Decimal("-0.04998")),    # 8,33 % van bruto
    ("4.1.1", "PENS", Decimal("-0.1134")),    # 18,9 % van bruto
    ("4.1.1", "SOC", Decimal("-0.066")),      # 11 % van bruto
    ("4.2", None, Decimal("-0.03")),
    ("4.3.4", None, Decimal("-0.02")),
    ("4.3.7", None, Decimal("-0.025")),
    ("4.4", None, Decimal("-0.08")),
]


def demo(db: Session, org: Organization) -> str:
    from .importers.stamdata import importeer_organisatie, importeer_rekeningschema
    from .inrichting import standaard_toewijzingen
    from .prognose import bereken

    if not (ORG_XLSX.exists() and REK_XLSX.exists()):
        return "• geen bronbestanden in seed_data/; stamdata via de UI importeren"
    res = importeer_rekeningschema(db, org.id, REK_XLSX.read_bytes())
    standaard_toewijzingen(db, org.id, res["schema_id"])
    importeer_organisatie(db, org.id, ORG_XLSX.read_bytes())

    def eerste_rekening(efj: str) -> int | None:
        gids = {g.id for g in db.execute(select(AccountGroup).where(AccountGroup.organization_id == org.id)).scalars()
                if (g.efj_code or "").startswith(efj)}
        return db.execute(select(Account.id).where(Account.group_id.in_(gids)).order_by(Account.nummer)).scalars().first()

    v = BudgetVersion(organization_id=org.id, naam=f"Demobegroting {DEMO_JAAR} (VOORBEELD)", basisjaar=DEMO_JAAR,
                      horizon_jaren=2)
    db.add(v)
    db.flush()
    kps = list(db.execute(select(OrgUnit).where(OrgUnit.organization_id == org.id, OrgUnit.begrootbaar.is_(True),
                                                OrgUnit.level == OrgLevel.KOSTENPLAATS)
                          .order_by(OrgUnit.sort_order)).scalars())[:40]
    bedragen = []
    totaal_rijks = Decimal(0)
    for i, kp in enumerate(kps):
        rijks = Decimal(900000 + (i * 137 % 23) * 50000)       # deterministisch, VOORBEELD
        totaal_rijks += rijks
        for efj, lc, aandeel in DEMO_REGELS:
            acc = eerste_rekening(efj)
            if acc is None:
                continue
            line = BudgetLine(version_id=v.id, org_unit_id=kp.id, account_id=acc, bron="demo")
            db.add(line)
            db.flush()
            if lc:
                db.add(BudgetLineKenmerk(budget_line_id=line.id, looncomponent_code=lc))
            for jaar, groei in ((DEMO_JAAR, Decimal(1)), (DEMO_JAAR + 1, Decimal("1.02"))):
                for m, b in zip(range(1, 13), verdeel(rijks * aandeel * groei, [1] * 12)):
                    bedragen.append({"line_id": line.id, "jaar": jaar, "maand": m, "bedrag": b})
    db.execute(BudgetAmount.__table__.insert(), bedragen)

    root = db.execute(select(OrgUnit).where(OrgUnit.organization_id == org.id, OrgUnit.parent_id.is_(None))).scalar()
    bank_acc = eerste_rekening("1.7")
    if bank_acc:
        b = Bankrekening(organization_id=org.id, iban="NL91ABNA0417164300", naam="Betaalrekening (demo)",
                         org_unit_id=root.id, account_id=bank_acc, kredietlimiet=(totaal_rijks * Decimal("0.03")).quantize(Decimal(1)),
                         minimum_saldo=(totaal_rijks * Decimal("0.05")).quantize(Decimal(1)))
        db.add(b)
        db.flush()
        db.add(BankSaldo(bankrekening_id=b.id, datum=date(DEMO_JAAR - 1, 12, 31),
                         saldo=(totaal_rijks * Decimal("0.07")).quantize(Decimal(1)), bron=SaldoBron.HANDMATIG))
    if bank_acc:
        _demo_realisatie(db, org, root, eerste_rekening)
    p = Liquiditeitsprognose(organization_id=org.id, naam=f"Prognose december {DEMO_JAAR - 1} (demo)",
                             budget_version_id=v.id, peildatum=date(DEMO_JAAR - 1, 12, 31), horizon_maanden=18)
    db.add(p)
    db.flush()
    r = bereken(db, p)
    _demo_sturing(db, org, v, p, eerste_rekening, totaal_rijks)
    db.commit()
    return f"✓ demo: {len(kps)} kostenplaatsen, {len(bedragen)} begrotingsbedragen, {r['regels']} kasstroomregels"


def _demo_realisatie(db: Session, org: Organization, root: OrgUnit, eerste_rekening) -> None:
    """Fase 2-demo (fictieve relaties): open posten per 31-12, een bankafschrift met deels
    matchbare mutaties en twee contracten."""
    from .engines.geld import rond
    from .enums import OpenPostSoort
    from .importers.bank import Afschrift, BankRegel
    from .models import OpenPost, Verplichting
    from .realisatie import schrijf_afschriften

    peil = date(DEMO_JAAR - 1, 12, 31)
    posten = [
        (OpenPostSoort.DEBITEUR, "Ouders groep 8 (demo)", "OB-2026-118", date(2026, 11, 30), Decimal("2450.00"), None),
        (OpenPostSoort.DEBITEUR, "Gemeente Voorbeeldstad (demo)", "GV-2026-07", date(2027, 1, 20), Decimal("38500.00"), None),
        (OpenPostSoort.DEBITEUR, "Sportvereniging Demo", "VH-2026-33", date(2026, 10, 15), Decimal("1200.00"), date(2027, 3, 1)),
        (OpenPostSoort.CREDITEUR, "Leermiddelen BV (demo)", "LM-90211", date(2027, 1, 15), Decimal("18750.00"), None),
        (OpenPostSoort.CREDITEUR, "ICT Diensten (demo)", "ICT-5521", date(2027, 1, 31), Decimal("9200.00"), None),
        (OpenPostSoort.CREDITEUR, "Schoonmaak Demo BV", "SD-1201", date(2026, 12, 20), Decimal("14300.00"), None),
    ]
    acc_ov = eerste_rekening("4.4")
    for soort, naam, nr, verval, bedrag, verwacht in posten:
        db.add(OpenPost(organization_id=org.id, soort=soort, relatie_naam=naam, factuurnummer=nr, vervaldatum=verval,
                        factuurdatum=verval - timedelta(days=30), bedrag_open=bedrag, peildatum=peil,
                        verwachte_betaaldatum=verwacht, account_id=acc_ov if soort == OpenPostSoort.CREDITEUR else None))
    db.flush()
    b = db.execute(select(Bankrekening).where(Bankrekening.organization_id == org.id)).scalar()
    regels = [
        BankRegel(date(2026, 12, 28), Decimal("2450.00"), None, "NL02RABO0123456789", "Fam. de Vries", "betaling OB-2026-118", "E2E-1"),
        BankRegel(date(2026, 12, 29), Decimal("-14300.00"), None, "NL20INGB0001234567", "Schoonmaak Demo BV", "factuur SD-1201", "E2E-2"),
        BankRegel(date(2026, 12, 30), Decimal("-312.40"), None, "NL55ABNA0000000001", "Telecom Demo", "abonnement december", "E2E-3"),
        BankRegel(date(2026, 12, 30), Decimal("-89.00"), None, None, "Webwinkel Demo", "bestelling 4471", "E2E-4"),
        BankRegel(date(2026, 12, 31), Decimal("650.00"), None, "NL69INGB0123456789", "Onbekende afzender", "terugbetaling", "E2E-5"),
    ]
    schrijf_afschriften(db, org.id, [Afschrift(b.iban, [], regels)], "demo-afschrift.xml")

    energie = db.execute(select(Kasstroompatroon).where(Kasstroompatroon.organization_id == org.id,
                                                        Kasstroompatroon.code == "ENERGIE_VOORSCHOT")).scalar()
    acc_energie, acc_schoon = eerste_rekening("4.3.4"), eerste_rekening("4.3.5")
    if acc_energie:
        db.add(Verplichting(organization_id=org.id, naam="Energiecontract 2027–2029 (demo)", relatie_naam="Energie Demo",
                            tegenrekening_iban="NL86INGB0002445588", account_id=acc_energie, org_unit_id=root.id,
                            patroon_id=energie.id if energie else None, termijnbedrag=Decimal("95000"),
                            startdatum=date(DEMO_JAAR, 1, 1), einddatum=date(DEMO_JAAR + 2, 12, 31),
                            verwacht_jaarbedrag=Decimal("1260000"), indexatie_pct=Decimal("0.03"), indexatiemaand=1))
    if acc_schoon:
        db.add(Verplichting(organization_id=org.id, naam="Schoonmaak (demo)", relatie_naam="Schoonmaak Demo BV",
                            tegenrekening_iban="NL20INGB0001234567", account_id=acc_schoon, org_unit_id=root.id,
                            termijnbedrag=rond(Decimal("14300")), startdatum=date(DEMO_JAAR - 1, 8, 1), einddatum=None))
    db.flush()


def _demo_sturing(db: Session, org: Organization, v: BudgetVersion, basis: Liquiditeitsprognose, eerste_rekening,
                  totaal_rijks: Decimal) -> None:
    """Fase 3-demo: sluitende beginbalans 2027 (fictief) en een scenario met eigen prognose."""
    from .enums import ScenarioMutatieSoort
    from .models import BalanceEntry, Scenario, ScenarioMutatie
    from .prognose import bereken

    def rek(efj: str, investering: bool | None = None) -> int | None:
        gids = {g.id for g in db.execute(select(AccountGroup).where(AccountGroup.organization_id == org.id)).scalars()
                if (g.efj_code or "") == efj or (g.efj_code or "").startswith(efj + ".")}
        q = select(Account).where(Account.group_id.in_(gids)).order_by(Account.nummer)
        for a in db.execute(q).scalars():
            if investering is None or (a.soort.value == "INVESTERINGEN") == investering:
                return a.id
        return None

    r = lambda x: (totaal_rijks * Decimal(x)).quantize(Decimal(1))  # noqa: E731
    posten = [(rek("1.2.1", True), r("0.50")), (rek("1.2.1", False), -r("0.20")), (rek("1.2.2", True), r("0.07")),
              (rek("1.5"), r("0.025")), (eerste_rekening("1.7"), r("0.07")), (rek("2.2"), -r("0.05")),
              (rek("2.4"), -r("0.09"))]
    posten = [(a, b) for a, b in posten if a]
    ev = rek("2.1")
    if not ev or len(posten) < 7:
        return
    posten.append((ev, -sum(b for _, b in posten)))         # sluitend
    for acc, bedrag in posten:
        db.add(BalanceEntry(organization_id=org.id, account_id=acc, jaar=DEMO_JAAR, maand=1, bedrag=bedrag,
                            is_beginbalans=True, toelichting="demo-beginbalans (fictief)"))
    s = Scenario(organization_id=org.id, naam="Leerlingendaling −3 % (demo)",
                 omschrijving="Rijksbijdragen −3 % vanaf het schooljaar 2027/28")
    db.add(s)
    db.flush()
    g31 = db.execute(select(AccountGroup.id).where(AccountGroup.organization_id == org.id,
                                                   AccountGroup.efj_code == "3.1")).scalar()
    if g31:
        db.add(ScenarioMutatie(scenario_id=s.id, soort=ScenarioMutatieSoort.PERCENTAGE, account_group_id=g31,
                               vanaf_jaar=DEMO_JAAR, vanaf_maand=8, percentage=Decimal("-0.03")))
    db.flush()
    sp = Liquiditeitsprognose(organization_id=org.id, naam=f"{basis.naam} — leerlingendaling", budget_version_id=v.id,
                              peildatum=basis.peildatum, horizon_maanden=basis.horizon_maanden, scenario_id=s.id)
    db.add(sp)
    db.flush()
    bereken(db, sp)


if __name__ == "__main__":
    with SessionLocal() as db:
        if seed(db):
            print("✓ seed geladen")
            print(demo(db, db.execute(select(Organization)).scalar()))
        else:
            print("• seed overgeslagen (organisatie bestaat al)")
