"""Kalender: perioden, betaaldata en werkdagen.

Werkdagen volgen de TARGET2/SEPA-sluitingsdagen (dagen waarop banken geen eurobetalingen
verwerken): weekend, 1 januari, Goede Vrijdag, Paasmaandag, 1 mei, 25 en 26 december.
Nationale feestdagen als Koningsdag of Hemelvaart zijn géén sluitingsdag voor het
betalingsverkeer en tellen dus als werkdag.
"""
from __future__ import annotations

import calendar
from datetime import date, timedelta
from functools import lru_cache
from typing import Callable

Periode = tuple[int, int]   # (jaar, maand)
Werkdagfunctie = Callable[[date], bool]


# --------------------------------------------------------------------------- #
# Perioden
# --------------------------------------------------------------------------- #
def plus_maanden(periode: Periode, n: int) -> Periode:
    jaar, maand = periode
    idx = jaar * 12 + (maand - 1) + n
    return idx // 12, idx % 12 + 1


def maandeinde(periode: Periode) -> date:
    jaar, maand = periode
    return date(jaar, maand, calendar.monthrange(jaar, maand)[1])


def dag_in_maand(periode: Periode, dag: int | None) -> date:
    """Dag `dag` van de maand, begrensd op de laatste dag (31 feb -> 28/29 feb). None = maandeinde."""
    einde = maandeinde(periode)
    if dag is None:
        return einde
    return date(periode[0], periode[1], max(1, min(dag, einde.day)))


# --------------------------------------------------------------------------- #
# Werkdagen
# --------------------------------------------------------------------------- #
def pasen(jaar: int) -> date:
    """Paaszondag (gregoriaans, algoritme van Meeus/Jones/Butcher)."""
    a = jaar % 19
    b, c = divmod(jaar, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    maand, dag = divmod(h + l_ - 7 * m + 114, 31)
    return date(jaar, maand, dag + 1)


@lru_cache(maxsize=256)
def target2_sluitingsdagen(jaar: int) -> frozenset[date]:
    p = pasen(jaar)
    return frozenset({
        date(jaar, 1, 1),
        p - timedelta(days=2),   # Goede Vrijdag
        p + timedelta(days=1),   # Paasmaandag
        date(jaar, 5, 1),
        date(jaar, 12, 25),
        date(jaar, 12, 26),
    })


def is_werkdag(d: date) -> bool:
    return d.weekday() < 5 and d not in target2_sluitingsdagen(d.year)


def volgende_werkdag(d: date, werkdag: Werkdagfunctie = is_werkdag) -> date:
    """`d` zelf als dat een werkdag is, anders de eerstvolgende werkdag."""
    while not werkdag(d):
        d += timedelta(days=1)
    return d


# --------------------------------------------------------------------------- #
# Betaaldatum
# --------------------------------------------------------------------------- #
def betaaldatum(periode: Periode, *, betaaldag: int | None = None, vertraging_maanden: int = 0,
                vertraging_dagen: int = 0, werkdag: Werkdagfunctie = is_werkdag) -> date:
    """Datumbepaling (ONTWERP §4.2): periode + vertraging_maanden -> betaaldag (of maandeinde)
    + vertraging_dagen, doorgeschoven naar de eerstvolgende werkdag."""
    p = plus_maanden(periode, vertraging_maanden)
    d = dag_in_maand(p, betaaldag) + timedelta(days=vertraging_dagen)
    return volgende_werkdag(d, werkdag)
