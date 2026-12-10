"""AFAS-koppeling zonder database: client (header, paginering, fouten), veldtoewijzing,
bank uit bankdagboeken, saldi en beginbalans — met handgerekende voorbeelden."""
from __future__ import annotations

import base64
import json
from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.enums import AfasOmgeving
from app.importers import afas as af
from app.importers.administratie import GrootboekRij
from app.koppelingen.afas_client import AfasClient, AfasFout, Filter, autorisatie, basis_url


# --------------------------------------------------------------------------- #
# Client
# --------------------------------------------------------------------------- #
def test_autorisatie_kaal_token_wordt_xml_in_base64():
    h = autorisatie("ABC123")
    assert h.startswith("AfasToken ")
    assert base64.b64decode(h.split(" ", 1)[1]).decode() == "<token><version>1</version><data>ABC123</data></token>"
    volledig = "<token><version>1</version><data>XYZ</data></token>"
    assert base64.b64decode(autorisatie(volledig).split(" ", 1)[1]).decode() == volledig


def test_basis_url_per_omgevingstype_en_validatie():
    assert basis_url("12345", AfasOmgeving.PRODUCTIE) == "https://12345.rest.afas.online/ProfitRestServices"
    assert basis_url("12345", AfasOmgeving.TEST).startswith("https://12345.resttest.afas.online")
    assert basis_url("12345", AfasOmgeving.ACCEPT).startswith("https://12345.restaccept.afas.online")
    for fout in ("12345.evil.com/x", "abc", "", "123"):
        with pytest.raises(AfasFout):
            basis_url(fout, AfasOmgeving.PRODUCTIE)


def test_paginering_filters_en_decimal():
    rows = [{"Nr": i, "Bedrag": 0.1 * i} for i in range(5)]
    gezien = []

    def handler(req: httpx.Request) -> httpx.Response:
        gezien.append(req)
        skip, take = int(req.url.params["skip"]), int(req.url.params["take"])
        body = json.dumps({"skip": skip, "take": take, "rows": rows[skip:skip + take]})
        return httpx.Response(200, text=body)

    c = AfasClient("12345", AfasOmgeving.PRODUCTIE, "T", transport=httpx.MockTransport(handler), take=2)
    uit = list(c.rijen("Klepsy_Test", [Filter("Boekdatum", ">=", "2027-01-01T00:00:00"), Filter("Dagboek", "=", "20")]))
    # 5 rijen per 2: pagina's 2 + 2 + 1 -> drie aanroepen, de laatste onvol
    assert len(gezien) == 3 and [r["Nr"] for r in uit] == [0, 1, 2, 3, 4]
    p = gezien[0].url.params
    assert p["filterfieldids"] == "Boekdatum,Dagboek" and p["operatortypes"] == "2,1"
    assert p["filtervalues"] == "2027-01-01T00:00:00,20"
    assert gezien[0].headers["Authorization"] == autorisatie("T")
    assert isinstance(uit[3]["Bedrag"], Decimal)       # nooit float


@pytest.mark.parametrize("code,tekst", [(401, "token"), (403, "app connector"), (404, "GetConnector"), (500, "kapot")])
def test_foutmeldingen(code, tekst):
    t = httpx.MockTransport(lambda req: httpx.Response(code, json={"externalMessage": "kapot"}))
    c = AfasClient("12345", AfasOmgeving.PRODUCTIE, "T", transport=t)
    with pytest.raises(AfasFout, match=tekst):
        list(c.rijen("Klepsy_Test"))


def test_ongeldige_connectornaam_of_filter():
    c = AfasClient("12345", AfasOmgeving.PRODUCTIE, "T", transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    with pytest.raises(AfasFout):
        list(c.rijen("../metainfo"))
    with pytest.raises(AfasFout):
        list(c.rijen("X", [Filter("Veld", "=", "a,b")]))


# --------------------------------------------------------------------------- #
# Veldtoewijzing
# --------------------------------------------------------------------------- #
def test_voorstel_en_ontbrekend():
    velden = [{"id": "Rekeningnummer", "label": "Rekeningnummer"}, {"id": "BkDt", "label": "Boekdatum"},
              {"id": "JrNr", "label": "Dagboek"}, {"id": "Boekstuknummer", "label": "Boekstuknummer"},
              {"id": "AmtDe", "label": "Bedrag debet"}, {"id": "AmtCr", "label": "Bedrag credit"}]
    v = af.stel_voor(af.GROOTBOEK_VELDEN, velden)
    assert v == {"dagboek": "JrNr", "boekstuk": "Boekstuknummer", "boekdatum": "BkDt", "grootboek": "Rekeningnummer",
                 "debet": "AmtDe", "credit": "AmtCr"}
    assert af.ontbrekend(af.GROOTBOEK_VELDEN, v, velden) == []
    fout = af.ontbrekend(af.GROOTBOEK_VELDEN, {**v, "debet": None, "kostenplaats": "Kp"}, velden)
    assert any("debet" in f for f in fout) and any("'Kp' bestaat niet" in f for f in fout)


def test_naar_rijen_zet_afas_datums_om():
    rijen = af.naar_rijen([{"BkDt": "2027-01-12T00:00:00Z", "Nr": "F-1"}], {"boekdatum": "BkDt", "factuurnummer": "Nr"},
                          {"soort": "DEBITEUR"})
    assert rijen[0].waarden == {"boekdatum": date(2027, 1, 12), "factuurnummer": "F-1", "soort": "DEBITEUR"}


# --------------------------------------------------------------------------- #
# Bank, saldo, beginbalans
# --------------------------------------------------------------------------- #
BANK, BANK2, DEB, LOON, EV = 1, 2, 5, 3, 9


def gb(regel, dagboek, account, bedrag, dag=12, org=None, oms=None, relatie=None):
    return GrootboekRij(regel, date(2027, 1, dag), account, Decimal(bedrag), org, None, None, dagboek, f"B{regel}",
                        oms, relatie)


def extra(periode=1, regel=None, factuur=None):
    return af.Extra(2027, periode, regel, factuur, None)


def voorbeeld():
    regels = [
        gb(1, "90", BANK, "200000", dag=1), gb(2, "90", EV, "-200000", dag=1),          # beginbalans
        gb(3, "20", BANK, "1250"), gb(4, "20", DEB, "-1250", relatie="J. Jansen"),      # ontvangst debiteur
        gb(5, "20", BANK, "-40000", dag=13), gb(6, "20", LOON, "40000", dag=13, org=100, oms="salarissen"),
        gb(7, "20", BANK, "-5000", dag=14), gb(8, "20", BANK2, "5000", dag=14),         # naar spaarrekening
        gb(9, "70", LOON, "100", dag=15), gb(10, "70", EV, "-100", dag=15),              # memoriaal
    ]
    ex = {r.regel: extra(0 if r.regel in (1, 2) else 1, regel=str(r.regel), factuur="F-1" if r.regel == 4 else None)
          for r in regels}
    return regels, ex


def test_bankregels_uit_bankdagboek():
    regels, ex = voorbeeld()
    uit, tel = af.bankregels(regels, ex, {"20": BANK}, doorgeef={DEB}, liquide={BANK, BANK2})
    # dagboek 20: regels 3/5/7 zijn de bankzijde (vervallen); 4 = debiteur (doorgeef, ongeclassificeerd);
    # 6 = loon (geboekt, -40.000 want tegenboeking debet); 8 = interne overboeking; dagboek 70/90 doet niet mee
    assert tel == {"doorgeef": 1, "geboekt": 1, "intern": 1}
    deb, loon = uit
    assert (deb.bedrag, deb.account_id, deb.tegenpartij_naam) == (Decimal("1250"), None, "J. Jansen")
    assert deb.omschrijving == "factuur F-1"            # factuurnummer als bewijs voor de open-postmatching
    assert (loon.bedrag, loon.account_id, loon.org_unit_id) == (Decimal("-40000"), LOON, 100)
    assert loon.sleutel == "afas:20:2027:B6:6"


def test_sleutel_zonder_regelnummer_is_stabiel_en_uniek():
    r = [gb(1, "20", LOON, "10"), gb(2, "20", LOON, "10")]
    r = [GrootboekRij(x.regel, x.boekdatum, x.account_id, x.bedrag, None, None, None, "20", "B1", None, None) for x in r]
    ex = {1: extra(), 2: extra()}
    a, _ = af.bankregels(r, ex, {"20": BANK}, set(), set())
    b, _ = af.bankregels(r, ex, {"20": BANK}, set(), set())
    assert [x.sleutel for x in a] == [x.sleutel for x in b] and a[0].sleutel != a[1].sleutel


def test_banksaldo_uit_beginbalans_en_mutaties():
    regels, ex = voorbeeld()
    saldi, meld = af.banksaldi(regels, ex, {BANK}, vanaf=date(2027, 1, 1))
    # 200.000 (beginbalans) + 1.250 - 40.000 - 5.000 = 156.250 op de laatste boekdatum (14-01)
    assert saldi == {BANK: (date(2027, 1, 14), Decimal("156250"))} and meld == []
    saldi, meld = af.banksaldi(regels, ex, {BANK}, vanaf=date(2027, 1, 5))
    assert saldi == {} and "na 1-1-2027" in meld[0]
    saldi, meld = af.banksaldi(regels[2:], ex, {BANK}, vanaf=date(2027, 1, 1))
    assert saldi == {} and "geen beginbalans" in meld[0]


def test_beginbalans_per_rekening():
    regels, ex = voorbeeld()
    assert af.beginbalans(regels, ex) == {2027: {(BANK, None): Decimal("200000"), (EV, None): Decimal("-200000")}}
