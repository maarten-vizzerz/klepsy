"""Tests voor de kasstroomgenerator, met handgerekende voorbeelden (ONTWERP §9).

Teken: Futuro-conventie — lasten negatief, baten positief; kasstroom houdt hetzelfde teken.
Werkdagen 2027: 1 jan (vr) Nieuwjaar, 26 mrt Goede Vrijdag, 29 mrt Paasmaandag;
28 feb = zondag, 31 jan = zondag, 25 dec = zaterdag.
"""
from datetime import date
from decimal import Decimal as D

from app.enums import Frequentie, Herkomst, InvestmentStatus, PatroonSoort
from app.engines.kasstroom_generator import genereer
from app.engines.typen import (
    AFGELEID_CYCLUS, AFGELEID_GEEN_BASIS, BALANSREKENING, CONFLICT, GEEN_PATROON, Investering,
)

from .fabriek import ACC, JAAR, KP_A, KP_B, lijn, maanden, patroon, toewijzing


def gen(lijnen, toewijzingen=(), patronen=(), **kw):
    return genereer(lijnen, toewijzingen, {p.id: p for p in patronen}, **kw)


def stromen(res, lijn_id=None, detail=None):
    return [(k.datum, k.bedrag) for k in res.kasstromen
            if (lijn_id is None or k.herkomst_id == lijn_id) and (detail is None or k.detail == detail)]


# --------------------------------------------------------------------------- #
# Basis
# --------------------------------------------------------------------------- #
def test_gelijk_maand_volgt_maandbedrag_op_betaaldag():
    p = patroon(1, PatroonSoort.GELIJK_MAAND, betaaldag=25)
    res = gen([lijn(1, "4110", maanden(-10000))], [toewijzing(1, 1, groep=41)], [p])
    s = stromen(res)
    assert len(s) == 12
    assert s[0] == (date(2027, 1, 25), D("-10000"))       # maandag
    # 25 april 2027 = zondag -> maandag 26 april
    assert (date(2027, 4, 26), D("-10000")) in s
    # 25 dec 2027 = za (en 26 dec zo/feestdag) -> maandag 27 december
    assert s[-1] == (date(2027, 12, 27), D("-10000"))
    assert res.totaal() == D("-120000")
    assert res.meldingen == []
    k = res.kasstromen[0]
    assert (k.herkomst, k.herkomst_id, k.patroon_id, k.toewijzing_id, k.periode) == (
        Herkomst.BEGROTING, 1, 1, 1, (2027, 1))


def test_zonder_patroon_default_maandeinde_en_melding():
    res = gen([lijn(1, "4410", {(JAAR, 3): D("-500")})])
    assert stromen(res) == [(date(2027, 3, 31), D("-500"))]
    assert [m.code for m in res.meldingen] == [GEEN_PATROON]


def test_baten_zijn_ontvangsten_en_totaal_blijft_gelijk():
    p = patroon(1, PatroonSoort.GELIJK_MAAND)
    lijnen = [lijn(1, "3110", maanden(100000)), lijn(2, "4410", maanden("-1234.56"))]
    res = gen(lijnen, [toewijzing(1, 1, groep=30), toewijzing(2, 1, groep=40)], [p])
    assert all(b > 0 for _, b in stromen(res, 1))
    assert all(b < 0 for _, b in stromen(res, 2))
    # zonder btw/niet-kas/afgeleid is de totale kasstroom gelijk aan het begrote saldo
    assert res.totaal() == D("1200000") + D("-14814.72")


def test_overige_lasten_30_dagen_na_maandeinde():
    # 31 jan + 30 dagen = 2 maart 2027 (di)
    p = patroon(1, PatroonSoort.GELIJK_MAAND, vertraging_dagen=30)
    res = gen([lijn(1, "4410", {(JAAR, 1): D("-500")})], [toewijzing(1, 1, groep=44)], [p])
    assert stromen(res) == [(date(2027, 3, 2), D("-500"))]


# --------------------------------------------------------------------------- #
# Loonkosten: vakantiegeld in mei, loonheffing m+1
# --------------------------------------------------------------------------- #
def test_vakantiegeld_in_mei():
    # Futuro begroot vakantiegeld als last per maand: 12 × -800 = -9.600, uitbetaald 25 mei
    p = patroon(1, PatroonSoort.EENMALIG, betaalmaanden=(5,), betaaldag=25)
    res = gen([lijn(1, "4120", maanden(-800))], [toewijzing(1, 1, rekening="4120")], [p])
    assert stromen(res) == [(date(2027, 5, 25), D("-9600"))]


def test_loonheffing_m_plus_1_afgeleid_van_brutoloon():
    # bruto -10.000/mnd op de 25e; loonheffing+premies = 30 % van de bruto-kasstroom, maand erna
    # aan het maandeinde. Jan: bruto 25-01 -> -3.000 op 28-02 (zo) = 01-03-2027.
    # Dec: bruto 27-12-2027 (na kerst) -> -3.000 op 31-01-2028 (ma).
    bruto = patroon(1, PatroonSoort.GELIJK_MAAND, betaaldag=25)
    lh = patroon(2, PatroonSoort.AFGELEID, basis_account_id=ACC["4110"], basis_pct=D("0.30"),
                 vertraging_maanden=1)
    lijnen = [lijn(1, "4110", maanden(-10000)),
              lijn(2, "4130", maanden(-3100))]          # eigen begroting vervalt (geen dubbeltelling)
    res = gen(lijnen, [toewijzing(1, 1, rekening="4110"), toewijzing(2, 2, rekening="4130")], [bruto, lh])
    s = stromen(res, 2)
    assert len(s) == 12
    assert s[0] == (date(2027, 3, 1), D("-3000.00"))
    assert s[-1] == (date(2028, 1, 31), D("-3000.00"))
    assert sum(b for _, b in s) == D("-36000")
    k = [k for k in res.kasstromen if k.herkomst_id == 2][0]
    assert k.herkomst == Herkomst.AFGELEID and k.periode == (2027, 1) and k.patroon_id == 2
    assert res.meldingen == []


def test_afgeleid_zoekt_basis_alleen_bij_dezelfde_eenheid():
    bruto = patroon(1, PatroonSoort.GELIJK_MAAND, betaaldag=25)
    lh = patroon(2, PatroonSoort.AFGELEID, basis_group_id=411, basis_pct=D("0.5"), vertraging_maanden=1)
    lijnen = [lijn(1, "4110", {(JAAR, 1): D("-1000")}, org_pad=KP_A),
              lijn(2, "4110", {(JAAR, 1): D("-4000")}, org_pad=KP_B),
              lijn(3, "4130", {(JAAR, 1): D("-1")}, org_pad=KP_A)]
    res = gen(lijnen, [toewijzing(1, 1, rekening="4110"), toewijzing(2, 2, rekening="4130")], [bruto, lh])
    assert [b for _, b in stromen(res, 3)] == [D("-500.00")]   # 50 % van kostenplaats A, niet B


def test_afgeleid_zonder_basis_verschuift_eigen_bedrag():
    # sociale lasten staan als eigen begrotingsregel (Futuro), afgedragen de maand erna
    p = patroon(1, PatroonSoort.AFGELEID, vertraging_maanden=1)
    res = gen([lijn(1, "4130", {(JAAR, 1): D("-3000")})], [toewijzing(1, 1, rekening="4130")], [p])
    assert stromen(res) == [(date(2027, 3, 1), D("-3000"))]


def test_afgeleid_zonder_basisregels_meldt():
    p = patroon(1, PatroonSoort.AFGELEID, basis_account_id=ACC["4110"], basis_pct=D("0.3"))
    res = gen([lijn(1, "4130", maanden(-100))], [toewijzing(1, 1, rekening="4130")], [p])
    assert res.kasstromen == []
    assert [m.code for m in res.meldingen] == [AFGELEID_GEEN_BASIS]


def test_afgeleide_kring_wordt_gemeld():
    a = patroon(1, PatroonSoort.AFGELEID, basis_account_id=ACC["4410"], basis_pct=D("0.1"))
    b = patroon(2, PatroonSoort.AFGELEID, basis_account_id=ACC["4130"], basis_pct=D("0.1"))
    lijnen = [lijn(1, "4130", maanden(-100)), lijn(2, "4410", maanden(-100))]
    res = gen(lijnen, [toewijzing(1, 1, rekening="4130"), toewijzing(2, 2, rekening="4410")], [a, b])
    assert res.kasstromen == []
    assert sorted((m.code, m.lijn_id) for m in res.meldingen if m.code == AFGELEID_CYCLUS) == [
        (AFGELEID_CYCLUS, 1), (AFGELEID_CYCLUS, 2)]


# --------------------------------------------------------------------------- #
# Energie: voorschot met jaarafrekening
# --------------------------------------------------------------------------- #
ENERGIE = dict(frequentie=Frequentie.MAAND, betaaldag=1, afreken_vertraging_maanden=3)


def test_energievoorschot_met_jaarafrekening():
    # begroot 12 × -1.200 = -14.400; voorschot 1.000/mnd -> 12 × -1.000 = -12.000
    # afrekening -14.400 - -12.000 = -2.400, drie maanden na het boekjaar: 1 maart 2028 (wo)
    p = patroon(1, PatroonSoort.VOORSCHOT_MET_AFREKENING, **ENERGIE)
    t = toewijzing(1, 1, groep=43, overrides={"voorschot_termijnbedrag": "1000"})
    res = gen([lijn(1, "4330", maanden(-1200))], [t], [p])
    v = stromen(res, detail="voorschot")
    assert len(v) == 12 and all(b == D("-1000") for _, b in v)
    assert v[0][0] == date(2027, 1, 4)        # 1 jan = Nieuwjaar, 2-3 jan weekend
    assert v[1][0] == date(2027, 2, 1)
    assert stromen(res, detail="afrekening") == [(date(2028, 3, 1), D("-2400"))]
    assert res.totaal() == D("-14400")


def test_energievoorschot_te_hoog_geeft_teruggave():
    # voorschot 1.300 -> -15.600; afrekening -14.400 - -15.600 = +1.200 (ontvangst)
    p = patroon(1, PatroonSoort.VOORSCHOT_MET_AFREKENING, **ENERGIE)
    t = toewijzing(1, 1, groep=43, overrides={"voorschot_termijnbedrag": 1300})
    res = gen([lijn(1, "4330", maanden(-1200))], [t], [p])
    assert stromen(res, detail="afrekening") == [(date(2028, 3, 1), D("1200"))]


def test_voorschot_zonder_bedrag_heeft_geen_afrekening():
    p = patroon(1, PatroonSoort.VOORSCHOT_MET_AFREKENING, frequentie=Frequentie.KWARTAAL, afrekenmaand=12)
    res = gen([lijn(1, "4330", maanden(-1200))], [toewijzing(1, 1, groep=43)], [p])
    assert [b for _, b in stromen(res)] == [D("-3600")] * 4
    assert stromen(res, detail="afrekening") == []


# --------------------------------------------------------------------------- #
# Termijnen en profielen
# --------------------------------------------------------------------------- #
def test_vast_termijn_restcent_in_laatste_termijn():
    # -1.000 over betaalmaanden jan/mei/sep: -333,33 / -333,33 / -333,34
    p = patroon(1, PatroonSoort.VAST_TERMIJN, betaalmaanden=(1, 5, 9))
    bedragen = maanden(0) | {(JAAR, 1): D("-1000")}
    res = gen([lijn(1, "4410", bedragen)], [toewijzing(1, 1, groep=44)], [p])
    assert [b for _, b in stromen(res)] == [D("-333.33"), D("-333.33"), D("-333.34")]
    assert res.totaal() == D("-1000")


def test_vast_termijn_per_kwartaal():
    p = patroon(1, PatroonSoort.VAST_TERMIJN, frequentie=Frequentie.KWARTAAL, betaaldag=15)
    res = gen([lijn(1, "4410", maanden(-100))], [toewijzing(1, 1, groep=44)], [p])
    # 15 jan 2027 (vr), 15 apr (do), 15 jul (do), 15 okt (vr)
    assert stromen(res) == [(date(2027, 1, 15), D("-300")), (date(2027, 4, 15), D("-300")),
                            (date(2027, 7, 15), D("-300")), (date(2027, 10, 15), D("-300"))]


def test_profiel_rijksbijdrage():
    # jaar 1.200.000; profiel jan-jul 7 %, aug 11 %, sep-dec 10 % (som 1,00); betaling rond de 20e
    profiel = {m: "0.07" for m in range(1, 8)} | {8: "0.11"} | {m: "0.10" for m in range(9, 13)}
    p = patroon(1, PatroonSoort.PROFIEL)
    t = toewijzing(1, 1, groep=31, overrides={"maandprofiel": profiel, "betaaldag": 20})
    res = gen([lijn(1, "3110", maanden(100000))], [t], [p])
    per = res.per_maand()
    assert per[(2027, 1)] == D("84000.00")
    assert per[(2027, 8)] == D("132000.00")
    assert per[(2027, 9)] == D("120000.00")
    assert res.totaal() == D("1200000")


def test_werkelijk_per_kwartaal_achteraf():
    # -300/mnd, afrekening per kwartaal op werkelijk verbruik, 30 dagen na kwartaaleinde
    # Q1: 31 mrt + 30 = 30 apr (vr); Q2: 30 jun + 30 = 30 jul (vr)
    p = patroon(1, PatroonSoort.WERKELIJK, frequentie=Frequentie.KWARTAAL, vertraging_dagen=30)
    res = gen([lijn(1, "4330", maanden(-300, tot=6))], [toewijzing(1, 1, groep=43)], [p])
    assert stromen(res) == [(date(2027, 4, 30), D("-900")), (date(2027, 7, 30), D("-900"))]


def test_patroonwissel_midden_in_het_jaar():
    # jan-jun maandelijks (6 × -100); vanaf juli per kwartaal: H2 = -600 over jul en okt
    maand = patroon(1, PatroonSoort.GELIJK_MAAND, betaaldag=15)
    kwartaal = patroon(2, PatroonSoort.VAST_TERMIJN, frequentie=Frequentie.KWARTAAL, betaaldag=15)
    tw = [toewijzing(1, 1, groep=44, tot=(2027, 6)), toewijzing(2, 2, groep=44, vanaf=(2027, 7))]
    res = gen([lijn(1, "4410", maanden(-100))], tw, [maand, kwartaal])
    per = res.per_maand()
    assert [per[(2027, m)] for m in range(1, 7)] == [D("-100")] * 6
    assert per[(2027, 7)] == D("-300") and per[(2027, 10)] == D("-300")
    assert (2027, 8) not in per
    assert res.totaal() == D("-1200")


# --------------------------------------------------------------------------- #
# Niet-kas, investeringen, btw, balans, conflicten
# --------------------------------------------------------------------------- #
def test_niet_kas_en_afschrijvingsrekening():
    nk = patroon(1, PatroonSoort.NIET_KAS)
    lijnen = [lijn(1, "4210", maanden(-5000)), lijn(2, "4410", maanden(-100))]
    # afschrijvingsrekening is automatisch NIET_KAS, ook zonder toewijzing (en zonder melding)
    res = gen(lijnen, [toewijzing(1, 1, rekening="4410")], [nk], niet_kas_account_ids=[ACC["4210"]])
    assert res.kasstromen == []
    assert res.meldingen == []


def test_investering_in_aanschafmaand():
    inv = [Investering(1, 100, 8, D("50000"), (2027, 8)),
           Investering(2, 100, 8, D("99999"), (2027, 9), InvestmentStatus.AFGEKEURD)]
    res = gen([], investeringen=inv)
    assert stromen(res) == [(date(2027, 8, 31), D("-50000"))]   # 31 aug 2027 = di
    assert res.kasstromen[0].herkomst == Herkomst.INVESTERING


def test_btw_opslag_en_afdracht():
    # kosten -1.000 (feb) + 21 % btw -> uitgave -1.210 op 28 feb (zo) = 1 maart;
    # voorbelasting Q1 terug (+210) uiterlijk einde van de maand na het kwartaal: 30 april (vr)
    p = patroon(1, PatroonSoort.GELIJK_MAAND, btw_pct=D("0.21"), btw_afdracht=True)
    res = gen([lijn(1, "4410", {(JAAR, 2): D("-1000")})], [toewijzing(1, 1, groep=44)], [p])
    assert stromen(res) == [(date(2027, 3, 1), D("-1210.00")), (date(2027, 4, 30), D("210.00"))]
    assert res.kasstromen[1].herkomst == Herkomst.AFGELEID
    assert res.kasstromen[1].detail == "btw-teruggave"


def test_btw_onderwijs_zonder_afdracht():
    p = patroon(1, PatroonSoort.GELIJK_MAAND, btw_pct=D("0"))
    res = gen([lijn(1, "4410", {(JAAR, 2): D("-1000")})], [toewijzing(1, 1, groep=44)], [p])
    assert [b for _, b in stromen(res)] == [D("-1000")]


def test_balansrekening_wordt_gemeld_en_overgeslagen():
    res = gen([lijn(1, "0200", {(JAAR, 1): D("1000")})])
    assert res.kasstromen == []
    assert [m.code for m in res.meldingen] == [BALANSREKENING]


def test_conflict_valt_terug_op_gelijk_maand_met_melding():
    a = patroon(1, PatroonSoort.EENMALIG, betaalmaanden=(5,))
    b = patroon(2, PatroonSoort.VAST_TERMIJN, frequentie=Frequentie.JAAR)
    tw = [toewijzing(1, 1, groep=44, org_unit_id=10), toewijzing(2, 2, groep=44, org_unit_id=10)]
    res = gen([lijn(1, "4410", maanden(-100))], tw, [a, b])
    assert len(stromen(res)) == 12
    conflicts = [m for m in res.meldingen if m.code == CONFLICT]
    assert len(conflicts) == 1 and conflicts[0].periode == (2027, 1)   # één melding, vroegste periode
