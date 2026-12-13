"""Fixtures voor API-integratietests tegen een aparte Postgres-database (klepsy_test).
Engine-tests hebben geen database nodig; API-tests worden overgeslagen als Postgres ontbreekt."""
from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

TEST_URL = os.environ.get("KLEPSY_TEST_DATABASE_URL",
                          "postgresql+psycopg://klepsy:klepsy@localhost:5545/klepsy_test")


@pytest.fixture(scope="session")
def test_engine():
    beheer_url = TEST_URL.rsplit("/", 1)[0] + "/postgres"
    naam = TEST_URL.rsplit("/", 1)[1]
    try:
        beheer = create_engine(beheer_url, isolation_level="AUTOCOMMIT")
        with beheer.connect() as c:
            if not c.execute(text("select 1 from pg_database where datname = :n"), {"n": naam}).first():
                c.execute(text(f'create database "{naam}"'))
        beheer.dispose()
    except Exception as e:  # pragma: no cover
        pytest.skip(f"Postgres niet bereikbaar voor API-tests: {e}")
    from app import models  # noqa: F401
    from app.database import Base
    eng = create_engine(TEST_URL)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def client(test_engine):
    from fastapi.testclient import TestClient

    from app.database import Base, get_db
    from app.main import app
    from app.models import Organization
    from app.seed import gebruikers, seed

    with test_engine.begin() as c:
        tabellen = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        c.execute(text(f"TRUNCATE {tabellen} RESTART IDENTITY CASCADE"))
    Sessie = sessionmaker(bind=test_engine, autoflush=False)
    with Sessie() as db:
        seed(db)
        os.environ.pop("SEED_ADMIN_EMAIL", None)      # tests gebruiken altijd de demo-accounts
        gebruikers(db, db.query(Organization).one())
        db.commit()

    def _db():
        db = Sessie()
        try:
            yield db
        finally:
            db.close()

    from app.config import settings
    verplicht = settings.twee_factor_verplicht
    settings.twee_factor_verplicht = False      # aan in de eigen tests (test_api_gebruikers.py)
    app.dependency_overrides[get_db] = _db
    with TestClient(app) as c:
        c.sessie = Sessie
        yield c
    app.dependency_overrides.clear()
    settings.twee_factor_verplicht = verplicht


def login(c, email="controller@klepsy.test"):
    r = c.post("/api/auth/login", json={"email": email, "password": "Welkom2026!"})
    assert r.status_code == 200, r.text
