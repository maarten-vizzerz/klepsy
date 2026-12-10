"""Patroon-resolver (ONTWERP §3.2, §4.1): welk kasstroompatroon geldt voor een begrotingsregel
in een periode? De meest specifieke geldige toewijzing wint.

Score per passende toewijzing:

    op rekening (account)                      +1000
    op verdichting                             +10 per niveau diepte (wortel = niveau 1)
    org_unit gevuld                            +100, plus +1 per niveau diepte (wortel = 0)
    kostendrager gevuld                        +50
    subsidie gevuld                            +50
    looncomponent gevuld (ONTWERP §5.2)        +50

Een toewijzing past als: zelfde rekeningschema; de rekening is gelijk of de verdichting ligt
op het pad van de rekening; de org-eenheid is leeg of ligt op het org-pad van de regel
(= de eenheid én alles eronder); kostendrager/subsidie/looncomponent zijn leeg of gelijk;
de periode valt binnen vanaf..tot.

Gelijke hoogste score = configuratiefout: melding CONFLICT en terugval op de systeemdefault
(GELIJK_MAAND), nooit een stille keuze. Geen toewijzing: default + melding GEEN_PATROON.
Patroon of overrides ongeldig: default + melding ONGELDIG_PATROON.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Mapping

from .kalender import Periode
from .typen import (
    CONFLICT, GEEN_PATROON, ONGELDIG_PATROON, STANDAARD_PATROON, Lijn, Melding, Patroon, Toewijzing,
)

PUNTEN_ACCOUNT = 1000
PUNTEN_PER_GROEPNIVEAU = 10
PUNTEN_ORG = 100
PUNTEN_PER_ORGNIVEAU = 1
PUNTEN_KOSTENDRAGER = 50
PUNTEN_SUBSIDIE = 50
PUNTEN_LOONCOMPONENT = 50


@dataclass(frozen=True)
class Kandidaat:
    toewijzing: Toewijzing
    score: int


@dataclass(frozen=True)
class Resolutie:
    """Effectief patroon voor (regel, periode), met de onderbouwing ('waarom').

    kandidaten: alle in deze periode passende toewijzingen, hoogste score eerst.
    toewijzing: de winnaar; None bij default (geen patroon, conflict of ongeldig).
    """
    patroon: Patroon
    toewijzing: Toewijzing | None
    score: int | None
    kandidaten: tuple[Kandidaat, ...]
    melding: Melding | None = None

    @property
    def toewijzing_id(self) -> int | None:
        return self.toewijzing.id if self.toewijzing else None

    def verklaring(self) -> str:
        if self.melding:
            return self.melding.tekst
        t = self.toewijzing
        assert t is not None
        overig = ", ".join(f"#{k.toewijzing.id} ({k.score})" for k in self.kandidaten[1:])
        return (f"toewijzing #{t.id} wint met score {self.score}"
                + (f"; ook passend: {overig}" if overig else ""))


def score(t: Toewijzing, lijn: Lijn) -> int | None:
    """Specificiteitsscore van toewijzing `t` voor regel `lijn` (zonder tijdscheck); None = past niet."""
    if t.schema_id != lijn.schema_id:
        return None
    s = t.extra_score
    if t.account_id is not None:
        if t.account_id != lijn.account_id:
            return None
        s += PUNTEN_ACCOUNT
    else:
        if t.account_group_id not in lijn.group_pad:
            return None
        s += PUNTEN_PER_GROEPNIVEAU * (lijn.group_pad.index(t.account_group_id) + 1)
    if t.org_unit_id is not None:
        if t.org_unit_id not in lijn.org_pad:
            return None
        s += PUNTEN_ORG + PUNTEN_PER_ORGNIVEAU * lijn.org_pad.index(t.org_unit_id)
    for eigen, van_lijn, punten in (
        (t.kostendrager_value_id, lijn.kostendrager_value_id, PUNTEN_KOSTENDRAGER),
        (t.subsidie_value_id, lijn.subsidie_value_id, PUNTEN_SUBSIDIE),
        (t.looncomponent_code, lijn.looncomponent_code, PUNTEN_LOONCOMPONENT),
    ):
        if eigen is not None:
            if eigen != van_lijn:
                return None
            s += punten
    return s


class PatroonResolver:
    """Resolver met caches: kandidaten per regel en effectief patroon per toewijzing worden één
    keer berekend, ook als veel perioden worden opgevraagd."""

    def __init__(self, toewijzingen: Iterable[Toewijzing], patronen: Mapping[int, Patroon]):
        self.toewijzingen = list(toewijzingen)
        self.patronen = patronen
        self._kandidaten: dict[int, list[Kandidaat]] = {}
        self._effectief: dict[int, Patroon | str] = {}   # str = foutmelding

    def kandidaten(self, lijn: Lijn) -> list[Kandidaat]:
        """Alle toewijzingen die (ongeacht de periode) op de regel passen, hoogste score eerst."""
        if lijn.id not in self._kandidaten:
            k = [Kandidaat(t, s) for t in self.toewijzingen if (s := score(t, lijn)) is not None]
            k.sort(key=lambda x: (-x.score, x.toewijzing.id))
            self._kandidaten[lijn.id] = k
        return self._kandidaten[lijn.id]

    def effectief_patroon(self, t: Toewijzing) -> Patroon | str:
        """Template + overrides; bij een fout de foutmelding (str)."""
        if t.id not in self._effectief:
            try:
                basis = self.patronen[t.patroon_id]
                p = basis.met_overrides(t.overrides)
                fouten = p.fouten()
                self._effectief[t.id] = p if not fouten else (
                    f"patroon {basis.code or t.patroon_id} via toewijzing #{t.id}: " + "; ".join(fouten))
            except (KeyError, ValueError, TypeError) as e:
                self._effectief[t.id] = f"toewijzing #{t.id}: {e}"
        return self._effectief[t.id]

    def resolveer(self, lijn: Lijn, periode: Periode) -> Resolutie:
        passend = tuple(k for k in self.kandidaten(lijn) if k.toewijzing.geldig_in(periode))
        if not passend:
            return Resolutie(STANDAARD_PATROON, None, None, (), Melding(
                GEEN_PATROON, f"geen patroon voor regel {lijn.id}; standaard GELIJK_MAAND gebruikt",
                lijn.id, periode))
        top = [k for k in passend if k.score == passend[0].score]
        if len(top) > 1:
            ids = tuple(k.toewijzing.id for k in top)
            return Resolutie(STANDAARD_PATROON, None, None, passend, Melding(
                CONFLICT, f"conflict voor regel {lijn.id}: toewijzingen "
                          f"{', '.join(f'#{i}' for i in ids)} hebben dezelfde score {top[0].score}",
                lijn.id, periode, ids))
        winnaar = passend[0]
        p = self.effectief_patroon(winnaar.toewijzing)
        if isinstance(p, str):
            return Resolutie(STANDAARD_PATROON, None, None, passend, Melding(
                ONGELDIG_PATROON, p, lijn.id, periode, (winnaar.toewijzing.id,)))
        return Resolutie(p, winnaar.toewijzing, winnaar.score, passend)


def resolveer_alles(lijnen: Iterable[Lijn], toewijzingen: Iterable[Toewijzing],
                    patronen: Mapping[int, Patroon],
                    perioden: Iterable[Periode] | None = None) -> dict[tuple[int, int, int], Resolutie]:
    """{(lijn_id, jaar, maand): Resolutie}. Zonder `perioden`: de perioden van de eigen bedragen."""
    r = PatroonResolver(toewijzingen, patronen)
    vast = list(perioden) if perioden is not None else None
    uit: dict[tuple[int, int, int], Resolutie] = {}
    for lijn in lijnen:
        for p in (vast if vast is not None else sorted(lijn.bedragen)):
            uit[(lijn.id, p[0], p[1])] = r.resolveer(lijn, p)
    return uit
