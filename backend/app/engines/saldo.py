"""Saldo-engine (ONTWERP §4.5): beginsaldo op peildatum + cumulatieve kasstromen -> saldoverloop
per maand en per dag, laagste punt, en signalering t.o.v. minimum_saldo en kredietlimiet.

- Kasstromen op of vóór de peildatum tellen niet mee (die zitten in het beginsaldo);
  kasstromen na het einde van de horizon ook niet.
- *Totaal* = alle bankrekeningen. *Direct beschikbaar* = zonder spaarrekeningen (beginsaldo én
  aan een spaarrekening toegewezen stromen). Niet-toegewezen stromen tellen in beide mee.
- Signalering gebeurt op 'direct beschikbaar': onder de som van de minimumsaldi
  (ONDER_MINIMUM) of onder −(som kredietlimieten) (KREDIETLIMIET_OVERSCHREDEN). Per soort wordt
  de eerste datum gemeld. Een beginsaldo van vóór de peildatum geeft SALDO_VEROUDERD.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable

from .geld import NUL
from .kalender import Periode, maandeinde, plus_maanden

ONDER_MINIMUM = "ONDER_MINIMUM"
KREDIETLIMIET_OVERSCHREDEN = "KREDIETLIMIET_OVERSCHREDEN"
SALDO_VEROUDERD = "SALDO_VEROUDERD"
GEEN_BEGINSALDO = "GEEN_BEGINSALDO"


@dataclass(frozen=True)
class Bankrekening:
    id: int
    naam: str
    beginsaldo: Decimal | None          # laatst bekende saldo op of vóór de peildatum
    saldo_datum: date | None
    kredietlimiet: Decimal = NUL
    minimum_saldo: Decimal | None = None
    is_spaarrekening: bool = False


@dataclass(frozen=True)
class Stroom:
    datum: date
    bedrag: Decimal
    bankrekening_id: int | None = None


@dataclass(frozen=True)
class Maandpunt:
    periode: Periode
    ontvangsten: Decimal
    uitgaven: Decimal
    saldo_eind: Decimal             # totaal
    beschikbaar_eind: Decimal       # direct beschikbaar
    laagste_beschikbaar: Decimal    # laagste dagsaldo binnen de maand (direct beschikbaar)


@dataclass(frozen=True)
class Signalering:
    code: str
    datum: date | None
    saldo: Decimal | None
    tekst: str


@dataclass(frozen=True)
class Saldoverloop:
    peildatum: date
    einddatum: date
    beginsaldo: Decimal
    begin_beschikbaar: Decimal
    minimum: Decimal | None          # som minimum_saldo (None = geen ingesteld)
    ondergrens: Decimal              # −som kredietlimiet
    maanden: list[Maandpunt]
    dagen: list[tuple[date, Decimal]]   # (datum, beschikbaar na die dag) — alleen dagen met stromen
    laagste: tuple[date, Decimal]
    signaleringen: list[Signalering]


def bereken(rekeningen: Iterable[Bankrekening], stromen: Iterable[Stroom], peildatum: date,
            horizon_maanden: int) -> Saldoverloop:
    reks = list(rekeningen)
    spaar = {r.id for r in reks if r.is_spaarrekening}
    eerste = (peildatum.year, peildatum.month)
    einde = maandeinde(plus_maanden(eerste, horizon_maanden - 1))

    signaleringen: list[Signalering] = []
    for r in reks:
        if r.beginsaldo is None:
            signaleringen.append(Signalering(GEEN_BEGINSALDO, None, None,
                                             f"{r.naam}: geen saldo bekend op of vóór {peildatum:%d-%m-%Y}"))
        elif r.saldo_datum and r.saldo_datum < peildatum:
            signaleringen.append(Signalering(SALDO_VEROUDERD, r.saldo_datum, r.beginsaldo,
                                             f"{r.naam}: laatst bekende saldo is van {r.saldo_datum:%d-%m-%Y}"))
    begin = sum((r.beginsaldo or NUL for r in reks), NUL)
    begin_besch = sum((r.beginsaldo or NUL for r in reks if r.id not in spaar), NUL)
    minima = [r.minimum_saldo for r in reks if r.minimum_saldo is not None and r.id not in spaar]
    minimum = sum(minima, NUL) if minima else None
    ondergrens = -sum((r.kredietlimiet for r in reks if r.id not in spaar), NUL)

    per_dag: dict[date, list[Decimal]] = defaultdict(lambda: [NUL, NUL])   # [totaal, beschikbaar]
    per_maand: dict[Periode, list[Decimal]] = defaultdict(lambda: [NUL, NUL])  # [ontvangsten, uitgaven]
    for s in stromen:
        if not (peildatum < s.datum <= einde) or not s.bedrag:
            continue
        per_dag[s.datum][0] += s.bedrag
        if s.bankrekening_id not in spaar:
            per_dag[s.datum][1] += s.bedrag
        pm = per_maand[(s.datum.year, s.datum.month)]
        pm[0 if s.bedrag > 0 else 1] += s.bedrag

    saldo, besch = begin, begin_besch
    laagste = (peildatum, besch)
    dagen: list[tuple[date, Decimal]] = []
    dag_iter = iter(sorted(per_dag.items()))
    volgende = next(dag_iter, None)
    maanden: list[Maandpunt] = []
    gemeld: set[str] = set()
    periode = eerste
    for _ in range(horizon_maanden):
        laagst_maand = besch
        eind = maandeinde(periode)
        while volgende and volgende[0] <= eind:
            d, (tot, bes) = volgende
            saldo += tot
            besch += bes
            dagen.append((d, besch))
            laagst_maand = min(laagst_maand, besch)
            if besch < laagste[1]:
                laagste = (d, besch)
            if minimum is not None and besch < minimum and ONDER_MINIMUM not in gemeld:
                gemeld.add(ONDER_MINIMUM)
                signaleringen.append(Signalering(ONDER_MINIMUM, d, besch,
                                                 f"direct beschikbaar saldo komt onder het minimum ({minimum})"))
            if besch < ondergrens and KREDIETLIMIET_OVERSCHREDEN not in gemeld:
                gemeld.add(KREDIETLIMIET_OVERSCHREDEN)
                signaleringen.append(Signalering(KREDIETLIMIET_OVERSCHREDEN, d, besch,
                                                 f"kredietlimiet overschreden (ondergrens {ondergrens})"))
            volgende = next(dag_iter, None)
        o, u = per_maand.get(periode, (NUL, NUL))
        maanden.append(Maandpunt(periode, o, u, saldo, besch, laagst_maand))
        periode = plus_maanden(periode, 1)

    return Saldoverloop(peildatum, einde, begin, begin_besch, minimum, ondergrens, maanden, dagen, laagste,
                        signaleringen)
