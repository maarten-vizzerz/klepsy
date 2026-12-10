"""Integratietest AFAS-koppeling tegen een nagebootste AFAS-omgeving (httpx.MockTransport):
token alleen schrijven, toets, synchronisatie (grootboek, bank, saldo, beginbalans, open posten,
matching), herhaalde synchronisatie (upsert, handmatig blijft, verdwenen regels eruit)."""
from __future__ import annotations

import json

import httpx
from sqlalchemy import select

from app.koppelingen import afas_sync
from app.koppelingen.afas_client import AfasClient

from .conftest import login
from .test_api import efj_xlsx, org_xlsx

IBAN = "NL91ABNA0417164300"
TOKEN = "GEHEIM-TOKEN-1234567890"


def mut(nr, dagboek, rek, debet=0, credit=0, dag=12, periode=1, kp=None, oms=None, relatie=None, factuur=None):
    return {"Boekjaar": 2027, "Periode": periode, "Dagboek": dagboek, "Boekstuknummer": f"{dagboek}-{nr}",
            "Volgnummer": nr, "Boekdatum": f"2027-01-{dag:02d}T00:00:00Z", "Rekeningnummer": rek,
            "Bedrag_debet": debet, "Bedrag_credit": credit, "Omschrijving": oms, "Kostenplaats": kp,
            "Kostendrager": None, "Naam_relatie": relatie, "Factuurnummer": factuur}


GROOTBOEK = [
    mut(1, "90", "11101", debet=200000, dag=1, periode=0), mut(2, "90", "21001", credit=200000, dag=1, periode=0),
    mut(3, "20", "11101", debet=1250), mut(4, "20", "15001", credit=1250, relatie="J. Jansen"),
    mut(5, "20", "11101", credit=40000, dag=13), mut(6, "20", "41101", debet=40000, dag=13, kp="KP100", oms="salarissen"),
    mut(7, "20", "11101", credit=300, dag=14), mut(8, "20", "44101", debet=300, dag=14, kp="KP100", oms="drukwerk"),
    mut(9, "70", "43401", debet=2000, dag=15, kp="KP100", oms="energie januari"), mut(10, "70", "24001", credit=2000, dag=15),
]
DEBITEUREN = [{"Debiteurnummer": "D1", "Naam": "J. Jansen", "Factuurnummer": "F-2027-001",
               "Factuurdatum": "2026-12-20T00:00:00Z", "Vervaldatum": "2027-01-10T00:00:00Z", "Openstaand": 1250}]
VELDEN = [{"id": k, "label": k} for k in GROOTBOEK[0]]


def nep_afas(grootboek: list[dict], verzoeken: list[httpx.Request]):
    def handler(req: httpx.Request) -> httpx.Response:
        verzoeken.append(req)
        pad = req.url.path.removeprefix("/ProfitRestServices")
        if pad == "/metainfo":
            return httpx.Response(200, json={"getConnectors": [{"id": c} for c in (
                "Klepsy_Grootboekmutaties", "Klepsy_OpenPostenDebiteuren")], "updateConnectors": []})
        if pad == "/metainfo/get/Klepsy_Grootboekmutaties":
            return httpx.Response(200, json={"fields": VELDEN})
        if pad == "/metainfo/get/Klepsy_OpenPostenDebiteuren":
            return httpx.Response(200, json={"fields": [{"id": k, "label": k} for k in DEBITEUREN[0]]})
        rows = {"/connectors/Klepsy_Grootboekmutaties": grootboek,
                "/connectors/Klepsy_OpenPostenDebiteuren": DEBITEUREN}.get(pad)
        if rows is None:
            return httpx.Response(404)
        skip, take = int(req.url.params["skip"]), int(req.url.params["take"])
        return httpx.Response(200, text=json.dumps({"skip": skip, "take": take, "rows": rows[skip:skip + take]}))
    return handler


def test_afas_keten(client, monkeypatch):
    login(client)
    client.post("/api/stamdata/rekeningschema", files={"file": ("efj.xlsx", efj_xlsx())})
    client.post("/api/stamdata/organisatie", files={"file": ("org.xlsx", org_xlsx())})
    reks = {a["nummer"]: a["id"] for a in client.get("/api/rekeningschema").json()["rekeningen"]}
    client.post("/api/bank/rekeningen", json={"iban": IBAN, "naam": "Betaal", "account_id": reks["11101"]})

    grootboek = list(GROOTBOEK)
    verzoeken: list[httpx.Request] = []
    echte = afas_sync.client_voor

    def nep_client(k, **kw):
        c = echte(k, transport=httpx.MockTransport(nep_afas(grootboek, verzoeken)))
        assert isinstance(c, AfasClient)
        return c
    monkeypatch.setattr(afas_sync, "client_voor", nep_client)

    inst = {"vanaf": "2027-01-01", "bankdagboeken": {"20": IBAN}, "doorgeefrekeningen": ["15001", "24001"],
            "open_posten": [afas_sync.STANDAARD_INSTELLINGEN["open_posten"][0]]}
    # ongeldig omgevingsnummer (komt in de host) -> 422
    assert client.post("/api/koppelingen", json={"naam": "AFAS", "omgeving_id": "1.evil.com", "token": TOKEN}
                       ).status_code == 422
    k = client.post("/api/koppelingen", json={"naam": "AFAS", "omgeving_id": "12345", "token": TOKEN,
                                              "instellingen": inst}).json()
    assert k["token_ingesteld"] and TOKEN not in json.dumps(k)
    assert TOKEN not in client.get("/api/koppelingen").text

    # token versleuteld in de database en niet in de audittrail
    from app.models import AuditLog, Koppeling
    with client.sessie() as db:
        opgeslagen = db.get(Koppeling, k["id"]).token_versleuteld
        assert opgeslagen and TOKEN not in opgeslagen
        assert all(TOKEN not in json.dumps(a.detail or {}) for a in db.execute(select(AuditLog)).scalars())

    t = client.post(f"/api/koppelingen/{k['id']}/toets").json()
    assert t["verbonden"] and [s["problemen"] for s in t["stromen"]] == [[], []]

    r = client.post(f"/api/koppelingen/{k['id']}/synchroniseer").json()
    assert r["ok"], r
    assert verzoeken[-2].url.params["filterfieldids"] == "Boekdatum"        # venster vanaf 1-1-2027
    # grootboek: alleen het memoriaal (2 regels); bankdagboek -> bankmutaties, periode 0 -> beginbalans
    assert r["grootboek"] == {"opgehaald": 10, "fouten": 0, "voorbeeldfouten": [], "weggeschreven": 2}
    assert (r["bank"]["nieuw"], r["bank"]["geboekt"], r["bank"]["doorgeef"]) == (3, 2, 1)
    # saldo = 200.000 + 1.250 - 40.000 - 300 = 160.950 op 14-01
    assert r["bank"]["saldi"] == {IBAN: {"datum": "2027-01-14", "saldo": "160950.00"}}
    assert r["beginbalans"] == [2027]
    # de debiteurontvangst stond op een doorgeefrekening -> matching vindt open post F-2027-001
    assert r["matching"]["open_post"] == 1 and r["open_posten"][0]["posten"] == 1

    muts = {m["bedrag"]: m for m in client.get("/api/realisatie/mutaties").json()["mutaties"]}
    assert muts[-40000.0]["classificatie_bron"] == "ADMINISTRATIE" and muts[-40000.0]["account_id"] == reks["41101"]
    assert muts[1250.0]["open_post_id"] and muts[1250.0]["account_id"] is None   # debiteur-open-post zonder rekening
    # handmatig herclassificeren van het drukwerk; blijft staan bij een volgende synchronisatie
    client.put(f"/api/realisatie/mutaties/{muts[-300.0]['id']}", json={"account_id": reks["43401"]})

    # tweede synchronisatie: salarisregel verdwenen uit AFAS, drukwerk ook (maar handmatig -> blijft)
    grootboek[:] = [g for g in GROOTBOEK if g["Volgnummer"] not in (5, 6, 7, 8)]
    r = client.post(f"/api/koppelingen/{k['id']}/synchroniseer").json()
    assert (r["bank"]["nieuw"], r["bank"]["bijgewerkt"], r["bank"]["verwijderd"], r["bank"]["handmatig_behouden"]) == (0, 1, 1, 1)
    assert r["grootboek"]["weggeschreven"] == 2                                # venster vervangen, niet verdubbeld
    bedragen = sorted(m["bedrag"] for m in client.get("/api/realisatie/mutaties").json()["mutaties"])
    assert bedragen == [-300.0, 1250.0]
    lijst = client.get("/api/koppelingen").json()[0]
    assert lijst["laatste_sync_status"]["ok"]

    # AFAS-fout -> geen halve synchronisatie, status met foutmelding
    monkeypatch.setattr(afas_sync, "client_voor", lambda k, **kw: echte(
        k, transport=httpx.MockTransport(lambda req: httpx.Response(401))))
    r = client.post(f"/api/koppelingen/{k['id']}/synchroniseer").json()
    assert not r["ok"] and "401" in r["fout"]
    assert client.get("/api/koppelingen").json()[0]["laatste_sync_status"]["ok"] is False
    assert len(client.get("/api/realisatie/mutaties").json()["mutaties"]) == 2
