"""Verplichtingen (contracten) -> kasstromen (ONTWERP §3.2 `verplichting`).

- Termijnen vallen in de termijnmaanden van het patroon (default: maandelijks) tussen startdatum
  en einddatum (of de opgegeven horizon bij een open einde).
- `termijnbedrag` is positief; het teken volgt uit het rekeningtype (KOSTEN -> uitgave).
- Indexatie: elke keer dat (jaar, indexatiemaand) ná de startmaand wordt gepasseerd, stijgt het
  termijnbedrag met `indexatie_pct` (samengesteld). Zonder indexatiemaand: op de verjaardag van
  de startmaand.
- VOORSCHOT_MET_AFREKENING met `verwacht_jaarbedrag`: per kalenderjaar
  afrekening = verwacht × (contractmaanden in dat jaar / 12) × index − som voorschotten,
  op de afrekenperiode van het patroon (zoals in de kasstroomgenerator).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from ..enums import AccountType, Herkomst, PatroonSoort
from .geld import NUL, rond
from .kalender import Periode, Werkdagfunctie, betaaldatum, is_werkdag, plus_maanden
from .typen import Kasstroom, Patroon

STANDAARD_CONTRACTPATROON = Patroon(soort=PatroonSoort.VAST_TERMIJN, code="CONTRACT_MAAND")


@dataclass(frozen=True)
class Contract:
    id: int
    account_id: int
    account_type: AccountType
    termijnbedrag: Decimal
    start: date
    eind: date | None = None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    patroon: Patroon = field(default=STANDAARD_CONTRACTPATROON)
    verwacht_jaarbedrag: Decimal | None = None
    indexatie_pct: Decimal = NUL
    indexatiemaand: int | None = None
    vervangt_begroting: bool = True


def _index(c: Contract, periode: Periode) -> Decimal:
    if not c.indexatie_pct:
        return Decimal(1)
    start = (c.start.year, c.start.month)
    im = c.indexatiemaand or c.start.month
    n = sum(1 for j in range(start[0], periode[0] + 1) if start < (j, im) <= periode)
    return (Decimal(1) + c.indexatie_pct) ** n


def contract_kasstromen(c: Contract, tot: date, werkdag: Werkdagfunctie = is_werkdag) -> list[Kasstroom]:
    """Alle kasstromen van het contract t/m de maand van `tot` (bij een open einde) of de einddatum."""
    p = c.patroon
    teken = Decimal(-1) if c.account_type in (AccountType.KOSTEN, AccountType.ACTIVA) else Decimal(1)
    laatst = c.eind if c.eind and c.eind < tot else tot
    termijnmaanden = set(range(1, 13)) if p.soort == PatroonSoort.GELIJK_MAAND else set(p.termijnmaanden())

    def ks(datum: date, bedrag: Decimal, periode: Periode, detail: str) -> Kasstroom:
        return Kasstroom(datum, bedrag, Herkomst.VERPLICHTING, c.id, c.account_id, c.org_unit_id,
                         c.kostendrager_value_id, c.subsidie_value_id, periode, p.id, None, detail)

    uit: list[Kasstroom] = []
    per_jaar: dict[int, list[Decimal]] = {}     # voorschotten per jaar
    maanden_per_jaar: dict[int, int] = {}
    per: Periode = (c.start.year, c.start.month)
    eind: Periode = (laatst.year, laatst.month)
    while per <= eind:
        maanden_per_jaar[per[0]] = maanden_per_jaar.get(per[0], 0) + 1
        if per[1] in termijnmaanden:
            bedrag = teken * rond(c.termijnbedrag * _index(c, per))
            datum = betaaldatum(per, betaaldag=p.betaaldag, vertraging_maanden=p.vertraging_maanden,
                                vertraging_dagen=p.vertraging_dagen, werkdag=werkdag)
            uit.append(ks(datum, bedrag, per, "termijn"))
            per_jaar.setdefault(per[0], []).append(bedrag)
        per = plus_maanden(per, 1)

    if p.soort == PatroonSoort.VOORSCHOT_MET_AFREKENING and c.verwacht_jaarbedrag is not None:
        for jaar, n in sorted(maanden_per_jaar.items()):
            # alleen jaren die volledig binnen het contract of de horizon zijn bepaald
            if c.eind is None and jaar == laatst.year and laatst.month != 12:
                continue
            verwacht = teken * rond(c.verwacht_jaarbedrag * Decimal(n) / 12 * _index(c, (jaar, 12)))
            afrekening = verwacht - sum(per_jaar.get(jaar, []), NUL)
            if afrekening:
                ap = plus_maanden((jaar, 12), p.afreken_vertraging_maanden) \
                    if p.afreken_vertraging_maanden is not None else (jaar, p.afrekenmaand or 12)
                datum = betaaldatum(ap, betaaldag=p.betaaldag, vertraging_dagen=p.vertraging_dagen, werkdag=werkdag)
                uit.append(ks(datum, afrekening, (jaar, 12), "afrekening"))
    return uit
