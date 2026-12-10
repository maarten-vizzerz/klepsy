"""Integratietest van fase 1: stamdata-import -> begroting -> bank -> prognose -> dashboard/matrix."""
from __future__ import annotations

import io

import openpyxl
from openpyxl.styles import Font
from sqlalchemy import func, select

from app.models import AuditLog

from .conftest import login


def efj_xlsx() -> bytes:
    """Mini-rekeningschema in het formaat van 'Rekeningschema met EFJ coderingen.xlsx'."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["EFJ coderingen"]); ws.append([]); ws.append([])
    ws.append(["Rekeningnummer", "Omschrijving", "Type rekening", "Rekeningsoort", "BTW toestaan",
               "Hoofdverdichting EFJ", "Hoofdverdichting", "Subverdichting", "Subverdichting", "Verdichting",
               "Verdichting", "Specificatie", "Specificatie"] + [None] * 8 + ["D/C-boeking code"])
    rij = lambda nr, oms, typ, h, hn, s=None, sn=None: [nr, oms, typ, "Overige", 0, h, hn, s, sn] + [None] * 12 + ["D"]  # noqa: E731
    ws.append(rij("11101", "Bank", "Activa", "1.7", "Liquide middelen"))
    ws.append(rij("81001", "Rijksbijdrage OCW", "Opbrengsten", "3.1", "Rijksbijdragen", "3.1.1", "Rijksbijdrage OCW"))
    ws.append(rij("41101", "Loonkosten regulier", "Kosten", "4.1", "Personeelslasten", "4.1.1", "Lonen en salarissen"))
    ws.append(rij("43401", "Gas", "Kosten", "4.3", "Huisvestingslasten", "4.3.4", "Energie en water"))
    ws.append(rij("43201", "Dotatie onderhoudsvoorziening", "Kosten", "4.3", "Huisvestingslasten", "4.3.3", "Onderhoud"))
    ws.append(rij("44101", "Administratie", "Kosten", "4.4", "Overige lasten", "4.4.1", "Administratie"))
    inv = rij("02101", "Gebouwen", "Activa", "1.2", "Materiële vaste activa", "1.2.1", "Gebouwen en terreinen")
    inv[3] = "Investeringen"
    ws.append(inv)
    ws.append(rij("02102", "Afschrijving gebouwen", "Activa", "1.2", "Materiële vaste activa", "1.2.1", "Gebouwen en terreinen"))
    ws.append(rij("15001", "Debiteuren", "Activa", "1.5", "Vorderingen"))
    ws.append(rij("21001", "Algemene reserve", "Passiva", "2.1", "Eigen vermogen"))
    ws.append(rij("24001", "Crediteuren", "Passiva", "2.4", "Kortlopende schulden"))
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()


def org_xlsx() -> bytes:
    """Mini-organisatieboom in het formaat van 'Organisatiestructuur.xlsx' (rood = niet begrootbaar)."""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Bestuur", "Sector", "Groep", "BRIN", "Sector2", "Kostenplaats"])
    ws.append(["Stichting Test", "BAO EN SBAO", "Groep Noord", "00AA", None, "KP100 Basisschool Noord"])
    ws.append([None, None, None, None, None, "KP199 Oud gebouw"])
    ws.cell(3, 6).font = Font(color="FFFF0000")
    buf = io.BytesIO(); wb.save(buf)
    return buf.getvalue()


BEGROTING = """schema;grootboek;kostenplaats;kostendrager;subsidie;jaar;maand;bedrag;looncomponent
EFJ;81001;KP100;;;2027;;1200000;
EFJ;41101;KP100;;;2027;;-600000;BRUTO
EFJ;41101;KP100;;;2027;;-48000;VAK
EFJ;41101;KP100;;;2027;;-180000;PENS
EFJ;43401;KP100;;;2027;;-24000;
EFJ;43201;KP100;;;2027;;-50000;
EFJ;44101;KP100;;NPO;2027;3;-1000;
"""


def test_fase1_keten(client):
    login(client)
    r = client.post("/api/stamdata/rekeningschema", files={"file": ("efj.xlsx", efj_xlsx())})
    assert r.status_code == 200, r.text
    assert r.json()["rekeningen"] == 11 and r.json()["standaardinrichting"]["patroontoewijzingen"] > 0
    r = client.post("/api/stamdata/organisatie", files={"file": ("org.xlsx", org_xlsx())})
    assert r.status_code == 200, r.text
    units = {u["code"]: u for u in client.get("/api/org-units").json()}
    assert units["KP100"]["begrootbaar"] and not units["KP199"]["begrootbaar"]

    v = client.post("/api/begrotingen", json={"naam": "Begroting 2027", "basisjaar": 2027, "horizon_jaren": 2}).json()
    # onbekende subsidie NPO: eerst geweigerd, daarna aangemaakt
    r = client.post(f"/api/begrotingen/{v['id']}/import", files={"file": ("b.csv", BEGROTING.encode())}).json()
    assert not r["geimporteerd"] and r["fouten"][0]["kolom"] == "subsidie" and r["fouten"][0]["voorstel"] == "aanmaken"
    r = client.post(f"/api/begrotingen/{v['id']}/import?onbekend=aanmaken",
                    files={"file": ("b.csv", BEGROTING.encode())}).json()
    assert r["geimporteerd"] and r["begrotingsregels"] == 7 and r["aangemaakt"]["subsidies"] == ["NPO"]
    tot = client.get(f"/api/begrotingen/{v['id']}/totalen").json()
    assert tot[0]["baten"] == 1200000 and tot[0]["lasten"] == -903000

    # effectief patroon + waarom
    eff = {(e["rekening"][:5], e["looncomponent"]): e
           for e in client.get(f"/api/patronen/effectief?version_id={v['id']}&jaar=2027").json()}
    assert eff[("41101", "VAK")]["patroon"] == "VAKANTIEGELD"
    assert eff[("41101", "PENS")]["patroon"] == "LOONHEFFING_PREMIES"
    assert eff[("43201", None)]["patroon"] == "DOTATIE_VOORZIENING"      # rekeningtoewijzing wint
    assert eff[("81001", None)]["patroon"] == "RIJKSBIJDRAGE_DUO"
    assert "wint met score" in eff[("41101", "VAK")]["verklaring"]

    # bank + beginsaldo
    acc_bank = [a for a in client.get("/api/rekeningschema").json()["rekeningen"] if a["nummer"] == "11101"][0]
    assert client.post("/api/bank/rekeningen", json={"iban": "NL91 ABNA 0417 1643 01", "naam": "x",
                                                     "account_id": acc_bank["id"]}).status_code == 422
    b = client.post("/api/bank/rekeningen", json={"iban": "NL91 ABNA 0417 1643 00", "naam": "Betaalrekening",
                                                  "account_id": acc_bank["id"], "kredietlimiet": "100000",
                                                  "minimum_saldo": "50000"}).json()
    client.post(f"/api/bank/rekeningen/{b['id']}/saldi", json={"datum": "2026-12-31", "saldo": "250000"})

    p = client.post("/api/prognoses", json={"naam": "Prognose jan 2027", "budget_version_id": v["id"],
                                            "peildatum": "2026-12-31", "horizon_maanden": 18}).json()
    assert p["regels"] > 0
    s = client.get(f"/api/prognoses/{p['id']}/saldo").json()
    assert len(s["maanden"]) == 18 and s["beginsaldo"] == 250000
    # alle kasstromen van 2027 vallen in het venster behalve de energie-afrekening (2028-03, ook binnen)
    # dotatie is niet-kas: totale kasstroom = 1.200.000 - 600.000 - 48.000 - 180.000 - 24.000 - 1.000
    assert round(s["maanden"][-1]["saldo"] - s["beginsaldo"], 2) == 347000

    m = client.get(f"/api/prognoses/{p['id']}/matrix").json()
    assert len(m["perioden"]) == 17 and m["perioden"][0] == "2027-01"     # dec heeft na 31-12 geen dagen
    assert m["saldo"]["2028-05"] == round(s["maanden"][-1]["beschikbaar"], 2)
    rij = [r for r in m["rijen"] if r["nummer"] == "41101"][0]
    assert rij["waarden"]["2027-05"] < -48000          # bruto + vakantiegeld in mei
    cel = client.get(f"/api/prognoses/{p['id']}/cel?van=2027-05-01&tot=2027-05-31&account_id={rij['account_id']}").json()
    assert {c["patroon"] for c in cel} >= {"BRUTOLOON", "VAKANTIEGELD"}

    # definitief = bevroren
    assert client.post(f"/api/prognoses/{p['id']}/definitief").status_code == 200
    assert client.post(f"/api/prognoses/{p['id']}/bereken").status_code == 409

    with client.sessie() as db:
        assert db.execute(select(func.count()).select_from(AuditLog)).scalar() >= 7


def test_rollen(client):
    login(client, "bestuurder@klepsy.test")
    assert client.post("/api/begrotingen", json={"naam": "x", "basisjaar": 2027}).status_code == 403
    assert client.get("/api/prognoses").status_code == 200
