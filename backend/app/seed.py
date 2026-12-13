"""Seed: demo-organisatie, demo-gebruikers, standaard kasstroomcategorieën en de onderwijs-
systeempatronen (ONTWERP §6). Idempotent: draait alleen als er nog geen organisatie is.

Let op: bedragen, percentages en profielen zijn VOORBEELDWAARDEN (instelbaar), niet
autoritatief — het DUO-betaalritme moet per sector/jaar worden ingesteld (open vraag §10.1).
Patroontoewijzingen op EFJ-verdichtingen volgen zodra het rekeningschema is geïmporteerd.

Daarna laadt `app.demo_vo` de fictieve VO-demodataset (7 scholen, ≈ € 78 mln baten); er zijn
geen bronbestanden nodig. Gebruikers: lokaal de demo-accounts met vast wachtwoord; in productie
(SEED_ADMIN_EMAIL gezet) alleen de beheerder uit SEED_ADMIN_EMAIL/WACHTWOORD/NAAM.

Gebruik:  PYTHONPATH=. .venv/bin/python -m app.seed
"""
from __future__ import annotations

import os

from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import SessionLocal
from .demo_vo import BESTUUR
from .enums import Frequentie, PatroonSoort, Role, Sector
from .models import GebruikerBeveiliging, Kasstroomcategorie, Kasstroompatroon, Organization, User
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
    org = Organization(naam=BESTUUR, sector=Sector.ONDERWIJS)
    db.add(org)
    db.flush()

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


def gebruikers(db: Session, org: Organization) -> str:
    """Productie (SEED_ADMIN_EMAIL gezet): alleen die beheerder, met het opgegeven wachtwoord.
    Anders (lokaal): de demo-gebruikers met het vaste demowachtwoord."""
    email = os.environ.get("SEED_ADMIN_EMAIL", "").strip().lower()
    if email:
        wachtwoord = os.environ.get("SEED_ADMIN_WACHTWOORD", "")
        if len(wachtwoord) < 12:
            raise SystemExit("SEED_ADMIN_WACHTWOORD ontbreekt of is korter dan 12 tekens")
        naam = os.environ.get("SEED_ADMIN_NAAM", "").strip() or "Beheerder"
        u = User(organization_id=org.id, email=email, naam=naam, role=Role.BEHEERDER,
                 password_hash=hash_password(wachtwoord))
        db.add(u)
        db.flush()
        # het wachtwoord uit .env is tijdelijk: bij de eerste keer inloggen wijzigen (en 2FA instellen)
        db.add(GebruikerBeveiliging(user_id=u.id, moet_wachtwoord_wijzigen=True, sessie_versie=0))
        return f"✓ beheerder {email} (wachtwoord wijzigen en 2FA instellen bij de eerste keer inloggen)"
    for mail, naam, role in GEBRUIKERS:
        db.add(User(organization_id=org.id, email=mail, naam=naam, role=role,
                    password_hash=hash_password(DEMO_WACHTWOORD)))
    return f"✓ demo-gebruikers (wachtwoord {DEMO_WACHTWOORD})"


if __name__ == "__main__":
    from .demo_vo import demo

    with SessionLocal() as db:
        if seed(db):
            org = db.execute(select(Organization)).scalar()
            print("✓ seed geladen")
            print(gebruikers(db, org))
            db.commit()
            print(demo(db, org))
        else:
            print("• seed overgeslagen (organisatie bestaat al)")
