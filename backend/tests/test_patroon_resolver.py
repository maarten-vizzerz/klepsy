"""Tests voor de patroon-resolver: meest specifieke toewijzing wint (ONTWERP §3.2/§4.1).

Scores (zie fabriek.py voor de bomen):
  verdichting 30/40 = niveau 1 -> 10; 31/41/42/43/44 -> 20; 411 -> 30
  org: bestuur 1 -> 100, school 10/20 -> 101, kostenplaats 100/200 -> 102
  rekening -> 1000; kostendrager/subsidie/looncomponent -> 50
"""
from decimal import Decimal as D

from app.enums import Frequentie, PatroonSoort
from app.engines.patroon_resolver import PatroonResolver, resolveer_alles, score
from app.engines.typen import CONFLICT, GEEN_PATROON, ONGELDIG_PATROON, STANDAARD_PATROON

from .fabriek import JAAR, KP_A, KP_B, SCHEMA, lijn, maanden, patroon, toewijzing

P_MAAND = patroon(1, PatroonSoort.GELIJK_MAAND, betaaldag=25)
P_TERMIJN = patroon(2, PatroonSoort.VAST_TERMIJN, frequentie=Frequentie.KWARTAAL)
P_EENMALIG = patroon(3, PatroonSoort.EENMALIG, betaalmaanden=(5,))
P_PROFIEL = patroon(4, PatroonSoort.PROFIEL, maandprofiel=tuple([D("0.08")] * 11 + [D("0.12")]))
PATRONEN = {p.id: p for p in (P_MAAND, P_TERMIJN, P_EENMALIG, P_PROFIEL)}

JAN = (JAAR, 1)


def los_op(lijn_, toewijzingen, periode=JAN, patronen=PATRONEN):
    return PatroonResolver(toewijzingen, patronen).resolveer(lijn_, periode)


def test_geen_toewijzing_geeft_default_met_melding():
    r = los_op(lijn(1, "4410", maanden(-100)), [])
    assert r.patroon is STANDAARD_PATROON
    assert r.patroon.soort == PatroonSoort.GELIJK_MAAND
    assert r.melding.code == GEEN_PATROON


def test_scores_handgerekend():
    l_ = lijn(1, "4110", {}, org_pad=KP_A, kostendrager_value_id=7)
    assert score(toewijzing(1, 1, groep=40), l_) == 10
    assert score(toewijzing(2, 1, groep=411), l_) == 30
    assert score(toewijzing(3, 1, groep=41, org_unit_id=1), l_) == 20 + 100 + 0
    assert score(toewijzing(4, 1, groep=41, org_unit_id=100), l_) == 20 + 100 + 2
    assert score(toewijzing(5, 1, groep=41, kostendrager_value_id=7), l_) == 20 + 50
    assert score(toewijzing(6, 1, rekening="4110", org_unit_id=10), l_) == 1000 + 101
    assert score(toewijzing(7, 1, groep=44), l_) is None                 # andere tak
    assert score(toewijzing(8, 1, groep=41, org_unit_id=20), l_) is None  # andere school
    assert score(toewijzing(9, 1, groep=41, kostendrager_value_id=8), l_) is None


def test_rekening_wint_van_verdichting():
    # verdichting 411 + kostenplaats = 30 + 102 = 132; rekening zonder meer = 1000
    t_groep = toewijzing(1, P_TERMIJN.id, groep=411, org_unit_id=100)
    t_rek = toewijzing(2, P_MAAND.id, rekening="4110")
    r = los_op(lijn(1, "4110", maanden(-100)), [t_groep, t_rek])
    assert r.toewijzing.id == 2 and r.score == 1000
    assert r.patroon == P_MAAND
    assert [k.toewijzing.id for k in r.kandidaten] == [2, 1]
    assert "wint met score 1000" in r.verklaring()


def test_diepere_verdichting_wint():
    r = los_op(lijn(1, "4110", maanden(-100)), [toewijzing(1, P_TERMIJN.id, groep=40),
                                                toewijzing(2, P_MAAND.id, groep=41)])
    assert r.toewijzing.id == 2 and r.score == 20


def test_overerving_door_de_orgboom():
    # toewijzing op school A geldt voor kostenplaats A (eronder), niet voor kostenplaats B
    t = toewijzing(1, P_TERMIJN.id, groep=43, org_unit_id=10)
    in_a = los_op(lijn(1, "4330", maanden(-100), org_pad=KP_A), [t])
    in_b = los_op(lijn(2, "4330", maanden(-100), org_pad=KP_B), [t])
    assert in_a.toewijzing.id == 1 and in_a.score == 20 + 101
    assert in_b.toewijzing is None and in_b.melding.code == GEEN_PATROON


def test_specifiekere_eenheid_wint():
    bestuur = toewijzing(1, P_MAAND.id, groep=43, org_unit_id=1)     # 20 + 100 = 120
    school_a = toewijzing(2, P_TERMIJN.id, groep=43, org_unit_id=10)  # 20 + 101 = 121
    assert los_op(lijn(1, "4330", maanden(-1), org_pad=KP_A), [bestuur, school_a]).toewijzing.id == 2
    assert los_op(lijn(2, "4330", maanden(-1), org_pad=KP_B), [bestuur, school_a]).toewijzing.id == 1


def test_conflicterende_toewijzingen_geven_melding_geen_stille_keuze():
    # kostendrager-toewijzing 20+50 = 70 en subsidie-toewijzing 20+50 = 70 -> gelijke score
    t_kd = toewijzing(1, P_TERMIJN.id, groep=41, kostendrager_value_id=7)
    t_sub = toewijzing(2, P_EENMALIG.id, groep=41, subsidie_value_id=9)
    l_ = lijn(1, "4110", maanden(-100), kostendrager_value_id=7, subsidie_value_id=9)
    r = los_op(l_, [t_kd, t_sub])
    assert r.melding.code == CONFLICT
    assert r.melding.toewijzing_ids == (1, 2)
    assert r.toewijzing is None
    assert r.patroon is STANDAARD_PATROON
    # een specifiekere derde toewijzing lost het conflict op
    t_beide = toewijzing(3, P_MAAND.id, groep=41, kostendrager_value_id=7, subsidie_value_id=9)
    assert los_op(l_, [t_kd, t_sub, t_beide]).toewijzing.id == 3


def test_geldigheid_in_de_tijd():
    # rijksbijdrage: profiel t/m juli 2027, vanaf augustus 2027 een nieuw termijnpatroon
    oud = toewijzing(1, P_PROFIEL.id, groep=31, tot=(2027, 7))
    nieuw = toewijzing(2, P_TERMIJN.id, groep=31, vanaf=(2027, 8))
    l_ = lijn(1, "3110", maanden(1000))
    res = resolveer_alles([l_], [oud, nieuw], PATRONEN)
    assert res[(1, 2027, 7)].toewijzing.id == 1
    assert res[(1, 2027, 8)].toewijzing.id == 2
    assert res[(1, 2027, 12)].patroon == P_TERMIJN
    # buiten beide geldigheden (2026) -> default
    r = PatroonResolver([oud, nieuw], PATRONEN).resolveer(l_, (2028, 1))
    assert r.toewijzing.id == 2
    r = PatroonResolver([nieuw], PATRONEN).resolveer(l_, (2027, 1))
    assert r.melding.code == GEEN_PATROON


def test_overrides_worden_samengevoegd_met_template():
    t = toewijzing(1, P_MAAND.id, groep=41, overrides={"betaaldag": 20, "vertraging_dagen": "3"})
    r = los_op(lijn(1, "4110", maanden(-1)), [t])
    assert r.patroon.betaaldag == 20 and r.patroon.vertraging_dagen == 3
    assert r.patroon.soort == PatroonSoort.GELIJK_MAAND
    assert P_MAAND.betaaldag == 25          # template ongewijzigd


def test_ongeldige_overrides_of_patroon_geven_melding():
    t_sleutel = toewijzing(1, P_MAAND.id, groep=41, overrides={"onbekend": 1})
    r = los_op(lijn(1, "4110", maanden(-1)), [t_sleutel])
    assert r.melding.code == ONGELDIG_PATROON and "onbekend" in r.melding.tekst
    assert r.patroon is STANDAARD_PATROON
    # profiel waarvan de som niet 1 is (11 × 0,08 + 0,20 = 1,08)
    t_profiel = toewijzing(2, P_PROFIEL.id, groep=31, overrides={"maandprofiel": {"12": "0.20"} | {
        str(m): "0.08" for m in range(1, 12)}})
    r = los_op(lijn(2, "3110", maanden(1)), [t_profiel])
    assert r.melding.code == ONGELDIG_PATROON and "1.08" in r.melding.tekst


def test_looncomponent_filtert_en_telt_mee():
    alg = toewijzing(1, P_MAAND.id, rekening="4110")                              # 1000
    vak = toewijzing(2, P_EENMALIG.id, rekening="4110", looncomponent_code="VAK")  # 1050
    bruto = lijn(1, "4110", maanden(-1), looncomponent_code="BRUTO")
    vakgeld = lijn(2, "4110", maanden(-1), looncomponent_code="VAK")
    assert los_op(bruto, [alg, vak]).toewijzing.id == 1
    r = los_op(vakgeld, [alg, vak])
    assert r.toewijzing.id == 2 and r.score == 1050


def test_ander_rekeningschema_past_niet():
    t = toewijzing(1, P_MAAND.id, groep=41, schema_id=SCHEMA + 1)
    assert los_op(lijn(1, "4110", maanden(-1)), [t]).melding.code == GEEN_PATROON
