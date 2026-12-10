"""Saldo-engine en kasstroomcategorieën, handgerekend."""
from datetime import date
from decimal import Decimal as D

from app.engines.categorie import CategorieToewijzing, Rekening, categorie_per_rekening
from app.engines.saldo import (
    GEEN_BEGINSALDO, KREDIETLIMIET_OVERSCHREDEN, ONDER_MINIMUM, SALDO_VEROUDERD, Bankrekening, Stroom, bereken,
)
from app.engines.typen import CONFLICT

PEIL = date(2026, 12, 15)
BETAAL = Bankrekening(1, "Betaalrekening", D("100000"), PEIL, kredietlimiet=D("50000"), minimum_saldo=D("20000"))
SPAAR = Bankrekening(2, "Spaarrekening", D("400000"), PEIL, is_spaarrekening=True)


def test_saldoverloop_per_maand_en_laagste_punt():
    # dec: +0 / jan: -150.000 (20-01) +60.000 (25-01) / feb: -10.000
    # beschikbaar: 100.000 -> -50.000 (20-01) -> 10.000 (25-01) -> 0 (feb)
    stromen = [Stroom(date(2026, 12, 10), D("-999")),       # vóór peildatum: telt niet
               Stroom(date(2027, 1, 20), D("-150000")),
               Stroom(date(2027, 1, 25), D("60000"), 1),
               Stroom(date(2027, 2, 26), D("-10000")),
               Stroom(date(2027, 3, 1), D("5000"), 2),          # op de spaarrekening
               Stroom(date(2027, 9, 1), D("-1"))]               # na de horizon (dec..mrt)
    v = bereken([BETAAL, SPAAR], stromen, PEIL, horizon_maanden=4)
    assert v.beginsaldo == D("500000") and v.begin_beschikbaar == D("100000")
    assert v.einddatum == date(2027, 3, 31)
    assert [m.periode for m in v.maanden] == [(2026, 12), (2027, 1), (2027, 2), (2027, 3)]
    jan = v.maanden[1]
    assert (jan.ontvangsten, jan.uitgaven) == (D("60000"), D("-150000"))
    assert jan.beschikbaar_eind == D("10000") and jan.laagste_beschikbaar == D("-50000")
    assert v.maanden[3].saldo_eind == D("500000") - D("100000") + D("5000")   # totaal incl. spaar
    assert v.maanden[3].beschikbaar_eind == D("0")
    assert v.laagste == (date(2027, 1, 20), D("-50000"))
    codes = {s.code: s for s in v.signaleringen}
    assert codes[ONDER_MINIMUM].datum == date(2027, 1, 20)          # onder 20.000
    assert KREDIETLIMIET_OVERSCHREDEN not in codes                   # -50.000 is niet onder -50.000


def test_kredietlimiet_overschreden_en_verouderd_saldo():
    oud = Bankrekening(1, "Betaal", D("1000"), date(2026, 11, 30), kredietlimiet=D("5000"))
    leeg = Bankrekening(3, "Nieuw", None, None)
    v = bereken([oud, leeg], [Stroom(date(2027, 1, 4), D("-6001"))], PEIL, 2)
    codes = [s.code for s in v.signaleringen]
    assert SALDO_VEROUDERD in codes and GEEN_BEGINSALDO in codes
    k = [s for s in v.signaleringen if s.code == KREDIETLIMIET_OVERSCHREDEN][0]
    assert (k.datum, k.saldo) == (date(2027, 1, 4), D("-5001"))


def test_categorie_meest_specifiek_wint():
    reks = [Rekening(1, 1, (40, 41, 411)), Rekening(2, 1, (40, 44)), Rekening(3, 1, (30,))]
    tw = [CategorieToewijzing(1, categorie_id=100, schema_id=1, account_group_id=40),   # lasten -> overige
          CategorieToewijzing(2, categorie_id=200, schema_id=1, account_group_id=41)]   # personeel
    cat, meld = categorie_per_rekening(reks, tw)
    assert cat == {1: 200, 2: 100, 3: None} and meld == []
    tw.append(CategorieToewijzing(3, categorie_id=300, schema_id=1, account_group_id=41))
    cat, meld = categorie_per_rekening(reks, tw)
    assert cat[1] is None and meld[0].code == CONFLICT


def test_paden_uit_ouders():
    from app.prognose import _paden
    p = _paden({1: None, 10: 1, 100: 10, 20: 1, 7: 8, 8: 7, 5: 99})
    assert p[100] == (1, 10, 100) and p[20] == (1, 20) and p[1] == (1,)
    assert set(p[7]) == {7, 8}            # kring: eindigt zonder oneindige lus
    assert p[5] == (5,)                   # ontbrekende ouder


def test_kolommen_weken_dan_maanden():
    from types import SimpleNamespace
    from app.prognose import kolommen
    p = SimpleNamespace(peildatum=date(2026, 12, 31), horizon_maanden=4)   # tot 31-03-2027
    k = kolommen(p, weken=3)
    # vr 1-1 t/m zo 3-1, ma 4-1 t/m zo 10-1, ma 11-1 t/m zo 17-1, dan rest jan, feb, mrt
    assert [(c["van"], c["tot"]) for c in k[:3]] == [(date(2027, 1, 1), date(2027, 1, 3)),
                                                     (date(2027, 1, 4), date(2027, 1, 10)),
                                                     (date(2027, 1, 11), date(2027, 1, 17))]
    assert [(c["key"], c["van"]) for c in k[3:]] == [("2027-01", date(2027, 1, 18)), ("2027-02", date(2027, 2, 1)),
                                                     ("2027-03", date(2027, 3, 1))]
    assert len(kolommen(p, 0)) == 3          # december heeft na de peildatum geen dagen meer
