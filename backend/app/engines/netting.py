"""Netting — opmaken van de begroting, geen dubbeltelling (ONTWERP §4.3).

Per *cel* = (rekening, org-eenheid, kostendrager, subsidie) × betaalmaand:

    rest = begroot − opgemaakt(realisatie + open posten + verplichtingen)
    begrensd tussen 0 en begroot (met teken): een cel wordt nooit groter of van teken gewisseld.

- Een *opmaker* (gerealiseerde bankmutatie, open post of verplichtingstermijn) maakt de cellen
  op in de maand van zijn datum. Lege sleutelvelden (bv. een bankmutatie zonder kostenplaats)
  matchen alles; een org-eenheid matcht zichzelf én alles eronder (met `org_paden`), zoals bij
  patroontoewijzingen. Het bedrag wordt naar rato van |begroot| over de passende cellen verdeeld.
  Zonder rekening maakt een opmaker niets op.
- `rest` wordt naar rato over de afzonderlijke begrote stromen van de cel verdeeld (exact op
  centen, restcent naar de laatste).
- Vóór/op de peildatum telt alleen realisatie: begrote stromen met datum ≤ peildatum vervallen,
  of — met `inhaal` — schuiven door naar de eerste werkdag na de peildatum.

Daarnaast `open_post_kasstromen`: open posten als eigen kasstromen op de (verwachte) betaaldatum;
vervallen posten op peildatum + n dagen.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Iterable, Mapping

from ..enums import Herkomst, OpenPostSoort
from .geld import NUL, rond, verdeel
from .kalender import Werkdagfunctie, is_werkdag, volgende_werkdag
from .typen import Kasstroom

REALISATIE = "REALISATIE"
OPEN_POST = "OPEN_POST"
VERPLICHTING = "VERPLICHTING"


@dataclass(frozen=True)
class Opmaker:
    datum: date
    bedrag: Decimal                 # met kasstroomteken
    soort: str                      # REALISATIE / OPEN_POST / VERPLICHTING
    account_id: int | None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None


@dataclass(frozen=True)
class OpenPost:
    id: int
    soort: OpenPostSoort
    bedrag_open: Decimal            # positief
    vervaldatum: date | None
    factuurdatum: date | None = None
    verwachte_betaaldatum: date | None = None
    account_id: int | None = None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None

    @property
    def bedrag(self) -> Decimal:
        return self.bedrag_open if self.soort == OpenPostSoort.DEBITEUR else -self.bedrag_open


@dataclass
class NettingResultaat:
    kasstromen: list[Kasstroom]
    begroot: Decimal                     # som van de begrote stromen vóór netting
    opgemaakt: dict[str, Decimal]        # per soort opmaker: werkelijk in mindering gebracht
    vervallen: Decimal                   # begroot, vóór de peildatum, niet ingehaald
    ingehaald: Decimal


def _sleutel(k) -> tuple:
    return (k.account_id, k.org_unit_id, k.kostendrager_value_id, k.subsidie_value_id)


def _past(opm: Opmaker, sleutel: tuple, org_paden: Mapping[int, tuple[int, ...]]) -> bool:
    acc, org, kd, sub = sleutel
    if opm.account_id is None or opm.account_id != acc:
        return False
    if opm.org_unit_id is not None and opm.org_unit_id != org and opm.org_unit_id not in org_paden.get(org, ()):
        return False
    return all(e is None or e == s for e, s in ((opm.kostendrager_value_id, kd), (opm.subsidie_value_id, sub)))


def _begrens(rest: Decimal, begroot: Decimal) -> Decimal:
    return max(begroot, min(NUL, rest)) if begroot < 0 else min(begroot, max(NUL, rest))


def net(begroot: Iterable[Kasstroom], opmakers: Iterable[Opmaker], peildatum: date, *, inhaal: bool = False,
        org_paden: Mapping[int, tuple[int, ...]] | None = None, werkdag: Werkdagfunctie = is_werkdag) -> NettingResultaat:
    stromen = list(begroot)
    cellen: dict[tuple, list[int]] = defaultdict(list)          # (sleutel, (j, m)) -> indexen
    for i, k in enumerate(stromen):
        cellen[(_sleutel(k), (k.datum.year, k.datum.month))].append(i)
    som_cel = {c: sum((stromen[i].bedrag for i in idx), NUL) for c, idx in cellen.items()}
    per_maand: dict[tuple, list[tuple]] = defaultdict(list)
    for c in cellen:
        per_maand[c[1]].append(c)

    opgemaakt_cel: dict[tuple, Decimal] = defaultdict(lambda: NUL)
    opgemaakt_soort_cel: dict[tuple, dict[str, Decimal]] = defaultdict(lambda: defaultdict(lambda: NUL))
    for o in opmakers:
        kandidaten = [c for c in per_maand.get((o.datum.year, o.datum.month), [])
                      if som_cel[c] and _past(o, c[0], org_paden or {})]
        if not kandidaten or not o.bedrag:
            continue
        delen = verdeel(o.bedrag, [abs(som_cel[c]) for c in kandidaten])
        for c, deel in zip(kandidaten, delen):
            opgemaakt_cel[c] += deel
            opgemaakt_soort_cel[c][o.soort] += deel

    eerste_dag = volgende_werkdag(peildatum + timedelta(days=1), werkdag)
    uit: list[Kasstroom] = []
    opgemaakt: dict[str, Decimal] = defaultdict(lambda: NUL)
    vervallen = ingehaald = NUL
    for c, idx in cellen.items():
        b = som_cel[c]
        rest = _begrens(b - opgemaakt_cel[c], b) if b else NUL
        # werkelijk in mindering gebracht, naar rato per soort
        werkelijk = b - rest
        tot_opm = sum(opgemaakt_soort_cel[c].values(), NUL)
        if werkelijk and tot_opm:
            for soort, v in opgemaakt_soort_cel[c].items():
                opgemaakt[soort] += rond(werkelijk * v / tot_opm)
        if not rest:
            continue
        nieuw = verdeel(rest, [abs(stromen[i].bedrag) for i in idx]) if len(idx) > 1 else [rest]
        for i, bedrag in zip(idx, nieuw):
            if not bedrag:
                continue
            k = stromen[i]
            if k.datum > peildatum:
                uit.append(replace(k, bedrag=bedrag))
            elif inhaal:
                ingehaald += bedrag
                uit.append(replace(k, datum=eerste_dag, bedrag=bedrag, detail=(k.detail + " inhaal").strip()))
            else:
                vervallen += bedrag
    uit.sort(key=lambda k: (k.datum, k.herkomst.value, k.herkomst_id or 0))
    return NettingResultaat(uit, sum((k.bedrag for k in stromen), NUL), dict(opgemaakt), vervallen, ingehaald)


def open_post_kasstromen(posten: Iterable[OpenPost], peildatum: date, *, vervallen_dagen: int = 14,
                         standaard_termijn_dagen: int = 30, werkdag: Werkdagfunctie = is_werkdag) -> list[Kasstroom]:
    """Open posten als kasstroom: verwachte betaaldatum > vervaldatum > factuurdatum + termijn.
    Ligt die datum op/vóór de peildatum (vervallen), dan peildatum + `vervallen_dagen`."""
    uit = []
    for p in posten:
        if not p.bedrag_open:
            continue
        d = p.verwachte_betaaldatum or p.vervaldatum or (
            p.factuurdatum + timedelta(days=standaard_termijn_dagen) if p.factuurdatum else None)
        detail = "open post"
        if d is None or d <= peildatum:
            d = peildatum + timedelta(days=vervallen_dagen)
            detail = "open post (vervallen)"
        d = volgende_werkdag(d, werkdag)
        uit.append(Kasstroom(d, rond(p.bedrag), Herkomst.OPEN_POST, p.id, p.account_id, p.org_unit_id,
                             p.kostendrager_value_id, p.subsidie_value_id, None, None, None, detail))
    return uit
