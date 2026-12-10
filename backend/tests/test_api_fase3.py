"""Integratietest fase 3: scenario + correctie, vergelijking, kasstroomoverzicht, kengetallen, export."""
from __future__ import annotations

import io

import openpyxl

from .conftest import login
from .test_api import BEGROTING, efj_xlsx, org_xlsx

# beginbalans 1-1-2027 (D = +), sluitend: 2.000k + -500k + 100k + 250k = 1.850k = 1.500k + 350k
BALANS = """grootboek;bedrag
02101;2000000
02102;-500000
15001;100000
11101;250000
21001;-1500000
24001;-350000
"""


def test_fase3_keten(client):
    login(client)
    client.post("/api/stamdata/rekeningschema", files={"file": ("efj.xlsx", efj_xlsx())})
    client.post("/api/stamdata/organisatie", files={"file": ("org.xlsx", org_xlsx())})
    v = client.post("/api/begrotingen", json={"naam": "B", "basisjaar": 2027, "horizon_jaren": 2}).json()
    client.post(f"/api/begrotingen/{v['id']}/import?onbekend=aanmaken", files={"file": ("b.csv", BEGROTING.encode())})
    reks = {a["nummer"]: a["id"] for a in client.get("/api/rekeningschema").json()["rekeningen"]}
    groep = {g["code"]: g["id"] for g in client.get("/api/rekeningschema").json()["verdichtingen"]}
    b = client.post("/api/bank/rekeningen", json={"iban": "NL91ABNA0417164300", "naam": "Betaal",
                                                  "account_id": reks["11101"], "minimum_saldo": "0"}).json()
    client.post(f"/api/bank/rekeningen/{b['id']}/saldi", json={"datum": "2026-12-31", "saldo": "250000"})

    basis = client.post("/api/prognoses", json={"naam": "Basis", "budget_version_id": v["id"],
                                                "peildatum": "2026-12-31", "horizon_maanden": 18}).json()

    # scenario: leerlingendaling -3 % op Rijksbijdragen vanaf aug 2027, extra inhuur -5.000/mnd, nabetaling +100.000
    s = client.post("/api/scenarios", json={"naam": "Krimp"}).json()
    assert client.post(f"/api/scenarios/{s['id']}/mutaties", json={
        "soort": "PERCENTAGE", "account_group_id": groep["3.1"], "vanaf_jaar": 2027, "vanaf_maand": 8,
        "percentage": "-0.03"}).status_code == 200
    assert client.post(f"/api/scenarios/{s['id']}/mutaties", json={
        "soort": "BEDRAG", "account_group_id": groep["4.4"], "bedrag": "-5000"}).status_code == 422   # alleen op rekening
    client.post(f"/api/scenarios/{s['id']}/mutaties", json={
        "soort": "BEDRAG", "account_id": reks["44101"], "vanaf_jaar": 2027, "vanaf_maand": 3, "tot_jaar": 2027,
        "tot_maand": 5, "bedrag": "-5000"})
    client.post("/api/correcties", json={"scenario_id": s["id"], "datum": "2027-06-15", "bedrag": "100000",
                                         "omschrijving": "Nabetaling", "toelichting": "Verwachte nabetaling DUO"})
    sc = client.post("/api/prognoses", json={"naam": "Krimp", "budget_version_id": v["id"], "peildatum": "2026-12-31",
                                             "horizon_maanden": 18, "scenario_id": s["id"]}).json()

    vg = client.get(f"/api/prognoses/vergelijk?a={basis['id']}&b={sc['id']}").json()
    cat = {r["naam"]: r["verschil"] for r in vg["categorieen"]}
    assert cat["Rijksbijdragen"] == -15000.0            # 5 mnd × 100.000 × -3 %, via het profiel verdeeld
    herk = {r["sleutel"]: r["verschil"] for r in vg["herkomsten"]}
    assert herk["SCENARIO"] == -15000.0                 # 3 × -5.000 (30 dagen na maandeinde, binnen horizon)
    assert herk["HANDMATIG"] == 100000.0
    assert len(vg["saldo_a"]) == len(vg["saldo_b"]) == 18

    ov = client.get(f"/api/prognoses/{basis['id']}/overzicht?per=jaar").json()
    assert ov["perioden"] == ["2027", "2028"]
    for j in ov["perioden"]:                            # begin + mutatie = eind
        assert round(ov["begin"][j] + ov["mutatie"][j], 2) == round(ov["eind"][j], 2)
    assert ov["rijen"][0]["naam"].startswith("Kasstroom uit operationele")

    # kengetallen: eerst zonder balans
    assert client.get(f"/api/prognoses/{basis['id']}/kengetallen").json()["balans"] is None
    r = client.post("/api/kengetallen/balans/import", data={"jaar": "2027"},
                    files={"file": ("balans.csv", BALANS.encode())}).json()
    assert r["geimporteerd"] and r["in_balans"]
    k = client.get(f"/api/prognoses/{basis['id']}/kengetallen").json()
    assert k["current_ratio"] == round(350000 / 350000, 2)              # (100k + 250k) / 350k = 1,00
    assert k["solvabiliteit2"] == round(1500000 / 1850000, 2)          # 0,81
    # normatief: 0,5 × 2.000k × 1,27 + 0 (geen overige MVA) + 5 % × 1.200.000 baten = 1.270.000 + 60.000
    assert k["normatief_ev"] == 1330000.0 and k["bovenmatig"] == 170000.0
    assert "BOVENMATIG_EV" in {x["code"] for x in k["signalen"]}
    client.put("/api/kengetallen/parameters/privaat_vermogen", json={"waarde": "500000"})
    assert client.get(f"/api/prognoses/{basis['id']}/kengetallen").json()["bovenmatig"] == -330000.0

    x = client.get(f"/api/prognoses/{basis['id']}/export.xlsx")
    assert x.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Per jaar", "Per maand", "Saldoverloop", "Detail"]
    assert wb["Detail"].max_row > 10
