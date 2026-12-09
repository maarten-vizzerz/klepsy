"""Tests voor de bouwstenen: exact verdelen (restcent) en werkdagen/betaaldata."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.engines.geld import decimaal, rond, verdeel
from app.engines.kalender import (
    betaaldatum, dag_in_maand, is_werkdag, pasen, plus_maanden, volgende_werkdag,
)


# --------------------------------------------------------------------------- #
# Geld
# --------------------------------------------------------------------------- #
def test_verdeel_restcent_in_laatste_termijn():
    # 100,00 / 3 = 33,333… -> 33,33 + 33,33 + 33,34
    assert verdeel(D("100.00"), [1, 1, 1]) == [D("33.33"), D("33.33"), D("33.34")]


def test_verdeel_negatief_bedrag_som_exact():
    # -1000 / 7 = -142,857… -> 6 × -142,86 = -857,16; laatste = -1000 - -857,16 = -142,84
    delen = verdeel(D("-1000"), [1] * 7)
    assert delen[:6] == [D("-142.86")] * 6
    assert delen[6] == D("-142.84")
    assert sum(delen) == D("-1000.00")


def test_verdeel_naar_gewicht_restcent_naar_laatste_met_gewicht():
    # 10,00 naar 1:1:1:0 -> 3,33 / 3,33 / 3,34 / 0 (restcent niet in de termijn met gewicht 0)
    assert verdeel(D("10"), [1, 1, 1, 0]) == [D("3.33"), D("3.33"), D("3.34"), D("0")]


def test_verdeel_fouten():
    with pytest.raises(ValueError):
        verdeel(D("10"), [])
    with pytest.raises(ValueError):
        verdeel(D("10"), [0, 0])
    with pytest.raises(ValueError):
        verdeel(D("10"), [1, -1])


def test_decimaal_en_rond():
    assert decimaal(0.08) == D("0.08")          # float via str, geen binaire ruis
    assert rond(D("2.345")) == D("2.35")
    assert rond(D("-2.345")) == D("-2.35")


# --------------------------------------------------------------------------- #
# Kalender
# --------------------------------------------------------------------------- #
def test_pasen():
    assert pasen(2024) == date(2024, 3, 31)
    assert pasen(2026) == date(2026, 4, 5)
    assert pasen(2027) == date(2027, 3, 28)


def test_target2_sluitingsdagen():
    assert not is_werkdag(date(2027, 1, 1))     # Nieuwjaar (vrijdag)
    assert not is_werkdag(date(2027, 3, 26))    # Goede Vrijdag
    assert not is_werkdag(date(2027, 3, 29))    # Paasmaandag
    assert not is_werkdag(date(2027, 5, 1))     # 1 mei
    assert is_werkdag(date(2027, 4, 27))        # Koningsdag: wél betalingsverkeer
    assert not is_werkdag(date(2027, 2, 28))    # zondag


def test_plus_maanden_over_jaargrens():
    assert plus_maanden((2027, 12), 1) == (2028, 1)
    assert plus_maanden((2027, 12), 3) == (2028, 3)
    assert plus_maanden((2027, 1), -1) == (2026, 12)


def test_dag_in_maand_begrensd():
    assert dag_in_maand((2027, 2), 31) == date(2027, 2, 28)
    assert dag_in_maand((2028, 2), 30) == date(2028, 2, 29)   # schrikkeljaar
    assert dag_in_maand((2027, 4), None) == date(2027, 4, 30)


def test_betaaldatum():
    # 25 jan 2027 = maandag
    assert betaaldatum((2027, 1), betaaldag=25) == date(2027, 1, 25)
    # loonheffing m+1, maandeinde: 28 feb 2027 = zondag -> maandag 1 maart
    assert betaaldatum((2027, 1), vertraging_maanden=1) == date(2027, 3, 1)
    # 31 jan + 30 dagen = 2 maart 2027 (dinsdag)
    assert betaaldatum((2027, 1), vertraging_dagen=30) == date(2027, 3, 2)
    # 1 jan 2027 = Nieuwjaar (vr) -> za/zo -> maandag 4 januari
    assert betaaldatum((2027, 1), betaaldag=1) == date(2027, 1, 4)


def test_volgende_werkdag_met_eigen_kalender():
    alleen_woensdag = lambda d: d.weekday() == 2  # noqa: E731
    assert volgende_werkdag(date(2027, 1, 4), alleen_woensdag) == date(2027, 1, 6)
