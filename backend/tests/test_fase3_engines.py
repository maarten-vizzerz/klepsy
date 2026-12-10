"""Fase 3: scenario's en kengetallen, handgerekend."""
from datetime import date
from decimal import Decimal as D

from app.engines.kasstroom_generator import genereer
from app.engines.kengetallen import Balans, balans_uit_rekeningen, bereken
from app.engines.scenario import Mutatie, RekeningInfo, markeer_scenario, pas_toe
from app.enums import AccountType, Herkomst, PatroonSoort, ScenarioMutatieSoort as S

from .fabriek import ACC, KP_A, KP_B, REKENING, lijn, maanden, patroon, toewijzing

REK = {acc: RekeningInfo(1, typ, pad) for acc, typ, pad in REKENING.values()}
PADEN = {100: KP_A, 200: KP_B, 10: (1, 10), 20: (1, 20), 1: (1,)}
HORIZON = ((2027, 1), (2027, 12))


def scen(lijnen, muts):
    return pas_toe(lijnen, muts, REK, {31: 1, 41: 1}, PADEN, 1, HORIZON)


def test_percentage_op_verdichting_eenheid_en_periode():
    # leerlingendaling -3 % op Rijksbijdragen (31) voor school A vanaf 2027-08
    a = lijn(1, "3110", maanden(100000), org_pad=KP_A)
    b = lijn(2, "3110", maanden(100000), org_pad=KP_B)
    uit, _, _ = scen([a, b], [Mutatie(1, S.PERCENTAGE, account_group_id=31, org_unit_id=10, vanaf=(2027, 8),
                                      percentage=D("-0.03"))])
    assert uit[0].bedragen[(2027, 7)] == D("100000") and uit[0].bedragen[(2027, 8)] == D("97000.00")
    assert uit[1].bedragen[(2027, 8)] == D("100000")          # school B buiten bereik


def test_percentage_schaalt_afgeleide_premies_mee():
    # bruto +10 % -> loonheffing (30 % afgeleid) stijgt mee: jan -10.000 -> -11.000, premie -3.300
    bruto = patroon(1, PatroonSoort.GELIJK_MAAND, betaaldag=25)
    lh = patroon(2, PatroonSoort.AFGELEID, basis_account_id=ACC["4110"], basis_pct=D("0.30"), vertraging_maanden=1)
    lijnen, _, _ = scen([lijn(1, "4110", {(2027, 1): D("-10000")}), lijn(2, "4130", {(2027, 1): D("-1")})],
                        [Mutatie(1, S.PERCENTAGE, account_id=ACC["4110"], percentage=D("0.10"))])
    res = genereer(lijnen, [toewijzing(1, 1, rekening="4110"), toewijzing(2, 2, rekening="4130")], {1: bruto, 2: lh})
    assert sorted(k.bedrag for k in res.kasstromen) == [D("-11000.00"), D("-3300.00")]


def test_vast_bedrag_wordt_regel_met_herkomst_scenario():
    # extra inhuur -5.000/mnd mrt t/m mei op overige lasten, kostenplaats A, patroon 30 dagen
    p = patroon(1, PatroonSoort.GELIJK_MAAND, vertraging_dagen=30)
    lijnen, extra, synth = scen([], [Mutatie(7, S.BEDRAG, account_id=ACC["4410"], org_unit_id=100, vanaf=(2027, 3),
                                             tot=(2027, 5), bedrag=D("-5000"))])
    res = genereer(lijnen, [toewijzing(1, 1, groep=44)], {1: p})
    stromen = markeer_scenario(res.kasstromen, synth)
    assert [(k.datum, k.bedrag, k.herkomst, k.herkomst_id) for k in stromen] == [
        (date(2027, 4, 30), D("-5000"), Herkomst.SCENARIO, 7),      # 31-03 + 30 dagen
        (date(2027, 5, 31), D("-5000"), Herkomst.SCENARIO, 7),      # 30-04 + 30
        (date(2027, 6, 30), D("-5000"), Herkomst.SCENARIO, 7)]      # 31-05 + 30


def test_patroonwissel_wint_van_elke_toewijzing():
    maand = patroon(1, PatroonSoort.GELIJK_MAAND)
    jaar = patroon(2, PatroonSoort.EENMALIG, betaalmaanden=(12,))
    lijnen, extra, _ = scen([lijn(1, "4410", maanden(-100))],
                            [Mutatie(3, S.PATROONWISSEL, account_id=ACC["4410"], patroon_id=2)])
    res = genereer(lijnen, [toewijzing(1, 1, rekening="4410")] + extra, {1: maand, 2: jaar})
    assert [k.bedrag for k in res.kasstromen] == [D("-1200")]  # alles in december


def test_kengetallen_handgerekend():
    b = Balans(2026, vlottende_activa_excl_liquide=D("600000"), liquide_middelen=D("1400000"),
               kortlopende_schulden=D("1600000"), eigen_vermogen=D("5000000"), voorzieningen=D("1000000"),
               totaal_vermogen=D("9000000"), aanschafwaarde_gebouwen=D("2000000"), boekwaarde_overige_mva=D("1500000"))
    # liquiditeit nu (600k + 1.400k) / 1.600k = 1,25; projectie: liquide 500k -> 1.100k/1.600k = 0,69 < 0,75
    k = bereken(b, totale_baten=D("20000000"), liquide_reeks=[((2027, 1), D("1400000")), ((2027, 5), D("500000"))])
    assert k.current_ratio == D("1.25")
    assert k.laagste_current_ratio == ((2027, 5), D("0.69"))
    assert k.solvabiliteit2 == D("0.67")                       # 6.000k / 9.000k
    # normatief: 0,5 × 2.000k × 1,27 = 1.270k + 1.500k + 5 % × 20.000k = 1.000k -> 3.770.000
    assert k.normatief_ev == D("3770000")
    assert k.bovenmatig == D("1230000")
    assert {s.code for s in k.signalen} == {"LIQUIDITEIT_PROGNOSE", "BOVENMATIG_EV"}
    # parameters zijn instelbaar
    k2 = bereken(b, D("20000000"), [], {"risicobuffer_pct": D("0.10"), "privaat_vermogen": D("1000000")})
    assert k2.normatief_ev == D("4770000") and k2.publiek_ev == D("4000000") and k2.bovenmatig == D("-770000")


def test_balans_uit_efj_rekeningen():
    saldi = [("1.2>1.2.1", "ACTIVA", True, D("2000000")), ("1.2>1.2.1", "ACTIVA", False, D("-800000")),
             ("1.2>1.2.2", "ACTIVA", True, D("900000")), ("1.5>1.5.1", "ACTIVA", False, D("300000")),
             ("1.7", "ACTIVA", False, D("1200000")), ("2.1>2.1.1", "PASSIVA", False, D("-2500000")),
             ("2.2", "PASSIVA", False, D("-400000")), ("2.4>2.4.7", "PASSIVA", False, D("-500000")),
             ("2.4>2.4.9", "ACTIVA", False, D("-200000"))]      # rekening-courant van type ACTIVA onder 2.4
    b = balans_uit_rekeningen(2026, saldi)
    assert (b.aanschafwaarde_gebouwen, b.boekwaarde_overige_mva) == (D("2000000"), D("900000"))
    assert (b.liquide_middelen, b.vlottende_activa_excl_liquide, b.kortlopende_schulden) == (D("1200000"), D("300000"), D("700000"))
    assert (b.eigen_vermogen, b.voorzieningen, b.totaal_vermogen) == (D("2500000"), D("400000"), D("3600000"))
