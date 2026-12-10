"""Integratietest fase 2: open posten + CAMT (matching, werklijst, regel) + verplichting -> netting."""
from __future__ import annotations

from .conftest import login
from .test_api import BEGROTING, efj_xlsx, org_xlsx

IBAN = "NL91ABNA0417164300"


def camt(*posten: str) -> bytes:
    return f"""<?xml version="1.0"?><Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.08"><BkToCstmrStmt>
<Stmt><Acct><Id><IBAN>{IBAN}</IBAN></Id></Acct>
<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">200000.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2027-01-15</Dt></Dt></Bal>
{''.join(posten)}</Stmt></BkToCstmrStmt></Document>""".encode()


def post(bedrag, cd, dag, naam, oms, iban=""):
    rol = "Dbtr" if cd == "CRDT" else "Cdtr"
    acct = f"<{rol}Acct><Id><IBAN>{iban}</IBAN></Id></{rol}Acct>" if iban else ""
    return (f"<Ntry><Amt Ccy='EUR'>{bedrag}</Amt><CdtDbtInd>{cd}</CdtDbtInd><Sts><Cd>BOOK</Cd></Sts>"
            f"<BookgDt><Dt>2027-01-{dag:02d}</Dt></BookgDt><NtryDtls><TxDtls><RltdPties><{rol}><Nm>{naam}</Nm></{rol}>{acct}"
            f"</RltdPties><RmtInf><Ustrd>{oms}</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>")


def test_fase2_keten(client):
    login(client)
    client.post("/api/stamdata/rekeningschema", files={"file": ("efj.xlsx", efj_xlsx())})
    client.post("/api/stamdata/organisatie", files={"file": ("org.xlsx", org_xlsx())})
    v = client.post("/api/begrotingen", json={"naam": "B", "basisjaar": 2027, "horizon_jaren": 2}).json()
    client.post(f"/api/begrotingen/{v['id']}/import?onbekend=aanmaken", files={"file": ("b.csv", BEGROTING.encode())})
    reks = {a["nummer"]: a["id"] for a in client.get("/api/rekeningschema").json()["rekeningen"]}
    kp = {u["code"]: u["id"] for u in client.get("/api/org-units").json()}
    b = client.post("/api/bank/rekeningen", json={"iban": IBAN, "naam": "Betaal", "account_id": reks["11101"]}).json()

    # open posten per 15-01: debiteur F-1 (vervallen), crediteur op 44101
    op = ("soort;relatie_naam;factuurnummer;vervaldatum;bedrag_open;grootboek;kostenplaats\n"
          "D;J. Jansen;F-2027-001;2027-01-10;1250;;\n"
          "C;Drukkerij;INV-77;2027-02-10;800;44101;KP100\n")
    r = client.post("/api/realisatie/open-posten/import", data={"peildatum": "2027-01-15"},
                    files={"file": ("op.csv", op.encode())}).json()
    assert r["geimporteerd"] and r["posten"] == 2

    # CAMT: Jansen betaalt F-1 (match), onbekende afschrijving (werklijst), dubbele import -> dedup
    bestand = camt(post("1250.00", "CRDT", 12, "J. Jansen", "betaling F-2027-001"),
                   post("40000.00", "DBIT", 13, "Salarisbureau", "salarissen januari", "NL20INGB0001234567"))
    r = client.post("/api/realisatie/bank/import", files={"file": ("afschrift.xml", bestand)}).json()
    assert (r["nieuw"], r["open_post"], r["onbekend"]) == (2, 1, 1)
    assert client.post("/api/realisatie/bank/import", files={"file": ("afschrift.xml", bestand)}).json()["dubbel"] == 2
    werk = client.get("/api/realisatie/mutaties?alleen_onbekend=true").json()["mutaties"]
    assert len(werk) == 1
    r = client.put(f"/api/realisatie/mutaties/{werk[0]['id']}", json={"account_id": reks["41101"], "org_unit_id": kp["KP100"],
                                                                      "maak_regel": True}).json()
    assert r["classificatie_bron"] == "HANDMATIG" and r["nieuwe_regel_id"]
    posten = {x["factuurnummer"]: x for x in client.get("/api/realisatie/open-posten").json()["posten"]}
    assert posten["F-2027-001"]["betaald_mutatie_id"] and not posten["INV-77"]["betaald_mutatie_id"]

    # energiecontract 1.500/mnd vervangt de begroting (2.000/mnd)
    client.post("/api/verplichtingen", json={"naam": "Energie", "account_id": reks["43401"], "org_unit_id": kp["KP100"],
                                             "termijnbedrag": "1500", "startdatum": "2027-01-01",
                                             "einddatum": "2027-12-31"})

    p = client.post("/api/prognoses", json={"naam": "P", "budget_version_id": v["id"], "peildatum": "2027-01-15",
                                            "horizon_maanden": 12}).json()
    n = p["netting"]
    assert n["opgemaakt"]["REALISATIE"] == -40000.0          # salarisbetaling maakt januari-bruto op
    assert n["open_posten"] == 1                             # F-1 is betaald, alleen de crediteur blijft
    assert n["verplichtingstermijnen"] == 12                 # maandeinde: ook 31-01 ligt na de peildatum

    m = client.get(f"/api/prognoses/{p['id']}/matrix?weken=true").json()
    assert [k["type"] for k in m["kolommen"]][:13] == ["week"] * 13 and m["kolommen"][13]["type"] == "maand"
    energie = next(r for r in m["rijen"] if r["nummer"] == "43401")
    # begroting energie 2.000/mnd (VOORSCHOT, gelijk verdeeld) min contract 1.500 = rest -500 per maand;
    # in de matrix samen weer -2.000 (rest + contracttermijn), per herkomst uit te splitsen
    assert energie["waarden"]["2027-06"] == -2000.0
    juni = client.get(f"/api/prognoses/{p['id']}/cel?van=2027-06-01&tot=2027-06-30&account_id={reks['43401']}").json()
    assert sorted((c["herkomst"], c["bedrag"]) for c in juni) == [("BEGROTING", -500.0), ("VERPLICHTING", -1500.0)]
    cel = client.get(f"/api/prognoses/{p['id']}/cel?van=2027-02-01&tot=2027-02-28&account_id={reks['44101']}").json()
    assert {c["herkomst"] for c in cel} >= {"OPEN_POST"}
