"""Gebruikersbeheer en verplichte beveiliging: aanmaken met scope en tijdelijk wachtwoord,
wachtwoord wijzigen bij de eerste keer, verplichte 2FA (controller/beheerder) met herstelcodes,
deactiveren (sessie ingetrokken), resets door de beheerder, en de audittrail."""
from __future__ import annotations

import json

import pyotp
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from .conftest import login

NIEUW = "Een-Sterk-Wachtwoord-2027"


@pytest.fixture()
def verplicht():
    from app.config import settings
    settings.twee_factor_verplicht = True
    yield
    settings.twee_factor_verplicht = False


def nieuwe_client(client) -> TestClient:
    from app.main import app
    c = TestClient(app)
    c.sessie = client.sessie
    return c


def audit_acties(client) -> list[tuple[str, dict]]:
    from app.models import AuditLog
    with client.sessie() as db:
        return [(a.action, a.detail or {}) for a in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars()]


def test_alleen_beheerder(client):
    login(client)                                                    # controller
    assert client.get("/api/gebruikers").status_code == 403
    assert client.post("/api/gebruikers", json={"naam": "X", "email": "x@x.nl", "role": "CONTROLLER"}).status_code == 403


def test_keten_tijdelijk_wachtwoord_2fa_en_herstelcodes(client, verplicht):
    # 2FA verplicht: ook de demobeheerder moet eerst 2FA instellen voordat hij iets mag
    login(client, "beheerder@klepsy.test")
    r = client.get("/api/gebruikers")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "TWEE_FACTOR_INSTELLEN"
    secret = client.post("/api/auth/2fa/setup").json()["secret"]
    codes = client.post("/api/auth/2fa/enable", json={"code": pyotp.TOTP(secret).now()}).json()["recovery_codes"]
    assert len(codes) == 10

    from .test_api import org_xlsx
    assert client.post("/api/stamdata/organisatie", files={"file": ("org.xlsx", org_xlsx())}).status_code == 200
    org = client.get("/api/org-units").json()
    school = next(u for u in org if u["level"] == "SCHOOL")
    r = client.post("/api/gebruikers", json={"naam": "Dirk Directeur", "email": "Dirk@School.nl", "role": "DIRECTEUR",
                                             "scopes": [{"org_unit_id": school["id"], "can_write": True}]})
    assert r.status_code == 200, r.text
    tijdelijk, dirk = r.json()["tijdelijk_wachtwoord"], r.json()["gebruiker"]
    assert dirk["email"] == "dirk@school.nl" and dirk["moet_wachtwoord_wijzigen"] and len(tijdelijk) == 19
    assert client.post("/api/gebruikers", json={"naam": "D2", "email": "dirk@school.nl", "role": "HR"}).status_code == 409
    # scope moet óf org óf verdichting zijn, en van de eigen organisatie
    assert client.post("/api/gebruikers", json={"naam": "Y", "email": "y@y.nl", "role": "HR",
                                                "scopes": [{}]}).status_code == 422
    assert client.post("/api/gebruikers", json={"naam": "Y", "email": "y@y.nl", "role": "HR",
                                                "scopes": [{"org_unit_id": 99999}]}).status_code == 422

    # Dirk logt in met het tijdelijke wachtwoord: eerst wijzigen, daarna pas verder
    d = nieuwe_client(client)
    me = d.post("/api/auth/login", json={"email": "dirk@school.nl", "password": tijdelijk}).json()["user"]
    assert me["moet_wachtwoord_wijzigen"] and not me["moet_2fa_instellen"]       # directeur: 2FA niet verplicht
    r = d.get("/api/prognoses")
    assert r.status_code == 403 and r.json()["detail"]["code"] == "WACHTWOORD_WIJZIGEN"
    assert d.post("/api/auth/wachtwoord", json={"huidig": tijdelijk, "nieuw": "kort"}).status_code == 422
    assert d.post("/api/auth/wachtwoord", json={"huidig": "fout", "nieuw": NIEUW}).status_code == 403
    me = d.post("/api/auth/wachtwoord", json={"huidig": tijdelijk, "nieuw": NIEUW}).json()
    assert not me["moet_wachtwoord_wijzigen"]
    assert d.get("/api/prognoses").status_code == 200                           # huidige sessie blijft geldig

    # beheerder: uitloggen en opnieuw met 2FA; een herstelcode werkt precies één keer
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"email": "beheerder@klepsy.test", "password": "Welkom2026!"}
                       ).json() == {"twofa_required": True}
    assert client.post("/api/auth/2fa/verify", json={"code": "000000"}).status_code == 401
    assert client.post("/api/auth/2fa/verify", json={"code": codes[0]}).status_code == 200
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"email": "beheerder@klepsy.test", "password": "Welkom2026!"})
    assert client.post("/api/auth/2fa/verify", json={"code": codes[0]}).status_code == 401
    assert client.post("/api/auth/2fa/verify", json={"code": codes[1]}).status_code == 200
    # 2FA uitzetten mag niet voor een verplichte rol
    assert client.post("/api/auth/2fa/disable", json={"password": "Welkom2026!"}).status_code == 403

    acties = audit_acties(client)
    namen = [a for a, _ in acties]
    for verwacht in ("2fa.enable", "gebruiker.create", "auth.wachtwoord_gewijzigd", "2fa.herstelcode_gebruikt",
                     "auth.2fa_mislukt", "auth.login"):
        assert verwacht in namen, verwacht
    alles = json.dumps(acties)
    assert tijdelijk not in alles and NIEUW not in alles and codes[2] not in alles


def test_deactiveren_resetten_en_sessies(client):
    login(client, "beheerder@klepsy.test")
    lijst = {u["email"]: u for u in client.get("/api/gebruikers").json()}
    ctrl, beheer = lijst["controller@klepsy.test"], lijst["beheerder@klepsy.test"]

    c = nieuwe_client(client)
    login(c)                                                         # controller ingelogd
    assert c.get("/api/prognoses").status_code == 200

    # wachtwoord-reset: lopende sessie eindigt, oude wachtwoord werkt niet meer, nieuw moet gewijzigd
    r = client.post(f"/api/gebruikers/{ctrl['id']}/wachtwoord-reset").json()
    assert r["gebruiker"]["moet_wachtwoord_wijzigen"]
    assert c.get("/api/prognoses").status_code == 401
    assert c.post("/api/auth/login", json={"email": "controller@klepsy.test", "password": "Welkom2026!"}).status_code == 401
    me = c.post("/api/auth/login", json={"email": "controller@klepsy.test", "password": r["tijdelijk_wachtwoord"]}
                ).json()["user"]
    assert me["moet_wachtwoord_wijzigen"]
    c.post("/api/auth/wachtwoord", json={"huidig": r["tijdelijk_wachtwoord"], "nieuw": NIEUW})
    assert c.get("/api/prognoses").status_code == 200

    # rol wijzigen beëindigt de sessie ook
    assert client.put(f"/api/gebruikers/{ctrl['id']}", json={"naam": "Chris", "email": "controller@klepsy.test",
                                                             "role": "BESTUURDER"}).status_code == 200
    assert c.get("/api/prognoses").status_code == 401
    c.post("/api/auth/login", json={"email": "controller@klepsy.test", "password": NIEUW})

    # deactiveren: sessie weg, inloggen kan niet, gebruiker blijft bestaan (audittrail)
    assert not client.post(f"/api/gebruikers/{ctrl['id']}/deactiveer").json()["is_active"]
    assert c.get("/api/auth/me").status_code == 401
    assert c.post("/api/auth/login", json={"email": "controller@klepsy.test", "password": NIEUW}).status_code == 401
    assert any(u["id"] == ctrl["id"] for u in client.get("/api/gebruikers").json())
    assert client.post(f"/api/gebruikers/{ctrl['id']}/activeer").json()["is_active"]

    # vangrails: jezelf niet deactiveren; de laatste beheerder niet weg-degraderen
    assert client.post(f"/api/gebruikers/{beheer['id']}/deactiveer").status_code == 409
    assert client.put(f"/api/gebruikers/{beheer['id']}", json={"naam": "B", "email": "beheerder@klepsy.test",
                                                               "role": "CONTROLLER"}).status_code == 409

    # 2FA-reset op een gebruiker met 2FA
    from app.models import User
    with client.sessie() as db:
        u = db.get(User, ctrl["id"])
        u.totp_enabled, u.totp_secret, u.recovery_codes = True, pyotp.random_base32(), ["x"]
        db.commit()
    r = client.post(f"/api/gebruikers/{ctrl['id']}/2fa-reset").json()
    assert not r["totp_enabled"] and r["herstelcodes_over"] is None

    namen = [a for a, _ in audit_acties(client)]
    for verwacht in ("gebruiker.wachtwoord_reset", "gebruiker.update", "gebruiker.deactiveer", "gebruiker.activeer",
                     "gebruiker.2fa_reset"):
        assert verwacht in namen, verwacht


def test_demo_zonder_verplichtingen(client):
    """Demo-omgeving: wachtwoord wijzigen en 2FA niet verplicht; het tijdelijke wachtwoord werkt gewoon."""
    from app.config import settings
    settings.wachtwoord_wijzigen_verplicht = False
    try:
        login(client, "beheerder@klepsy.test")
        r = client.post("/api/gebruikers", json={"naam": "Marc", "email": "marc@demo.nl", "role": "CONTROLLER"}).json()
        m = nieuwe_client(client)
        me = m.post("/api/auth/login", json={"email": "marc@demo.nl", "password": r["tijdelijk_wachtwoord"]}).json()["user"]
        assert not me["moet_wachtwoord_wijzigen"] and not me["moet_2fa_instellen"]
        assert m.get("/api/prognoses").status_code == 200
    finally:
        settings.wachtwoord_wijzigen_verplicht = True
