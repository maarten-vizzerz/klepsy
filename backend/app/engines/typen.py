"""Gedeelde dataclasses voor de kasstroom-engines. Geen DB: routers vertalen ORM-rijen hiernaar."""
from __future__ import annotations

from dataclasses import dataclass, field, fields, replace
from datetime import date
from decimal import Decimal
from typing import Any, Mapping

from ..enums import AccountType, Frequentie, Herkomst, InvestmentStatus, PatroonSoort
from .geld import NUL, decimaal
from .kalender import Periode

# Termijnmaanden per frequentie — termijn aan het begin van het tijdvak (vooruitbetaling).
TERMIJNMAANDEN: dict[Frequentie, tuple[int, ...]] = {
    Frequentie.MAAND: tuple(range(1, 13)),
    Frequentie.KWARTAAL: (1, 4, 7, 10),
    Frequentie.HALFJAAR: (1, 7),
    Frequentie.JAAR: (1,),
}
# Lengte van een tijdvak in maanden (voor WERKELIJK: afrekening na afloop van het tijdvak).
TIJDVAK_MAANDEN: dict[Frequentie, int] = {
    Frequentie.MAAND: 1, Frequentie.KWARTAAL: 3, Frequentie.HALFJAAR: 6, Frequentie.JAAR: 12,
}


# --------------------------------------------------------------------------- #
# Meldingen (signalering, nooit stille keuzes)
# --------------------------------------------------------------------------- #
GEEN_PATROON = "GEEN_PATROON"                # geen toewijzing -> systeemdefault GELIJK_MAAND
CONFLICT = "CONFLICT"                        # gelijke hoogste score -> configuratiefout
ONGELDIG_PATROON = "ONGELDIG_PATROON"        # patroon/overrides kloppen niet -> default
BALANSREKENING = "BALANSREKENING"            # begrotingsregel op balansrekening: geen kasstroom
AFGELEID_CYCLUS = "AFGELEID_CYCLUS"          # basis-verwijzingen vormen een kring
AFGELEID_GEEN_BASIS = "AFGELEID_GEEN_BASIS"  # AFGELEID met basis, maar geen basisregels gevonden


@dataclass(frozen=True)
class Melding:
    code: str
    tekst: str
    lijn_id: int | None = None
    periode: Periode | None = None
    toewijzing_ids: tuple[int, ...] = ()


# --------------------------------------------------------------------------- #
# Patroon
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Patroon:
    """Effectief kasstroompatroon (template + eventuele overrides van de toewijzing).

    `maandprofiel` is een tuple van 12 fracties (index 0 = januari).
    `voorschot_termijnbedrag` (positief) is geen templatekolom maar wordt per toewijzing via
    `overrides` gezet, of later door een verplichting; leeg = voorschot = begroting / termijnen.
    """
    soort: PatroonSoort
    id: int | None = None
    code: str = ""
    frequentie: Frequentie | None = None
    betaalmaanden: tuple[int, ...] | None = None
    betaaldag: int | None = None                    # None = maandeinde
    vertraging_dagen: int = 0
    vertraging_maanden: int = 0
    maandprofiel: tuple[Decimal, ...] | None = None
    afrekenmaand: int | None = None
    afreken_vertraging_maanden: int | None = None
    btw_pct: Decimal = NUL
    btw_afdracht: bool = False
    basis_account_id: int | None = None
    basis_group_id: int | None = None
    basis_pct: Decimal | None = None
    voorschot_termijnbedrag: Decimal | None = None

    # ---- constructie ------------------------------------------------------ #
    @classmethod
    def uit_dict(cls, d: Mapping[str, Any]) -> Patroon:
        """Bouw een patroon uit een dict (ORM-kolommen of JSON); zet typen om naar Decimal/enum."""
        return cls(**{k: _converteer(k, v) for k, v in d.items() if k in _VELDEN})

    def met_overrides(self, overrides: Mapping[str, Any] | None) -> Patroon:
        """Pas per-toewijzing afwijkingen toe. Onbekende sleutels -> ValueError."""
        if not overrides:
            return self
        onbekend = set(overrides) - _OVERRIDEBAAR
        if onbekend:
            raise ValueError(f"onbekende override(s): {', '.join(sorted(onbekend))}")
        return replace(self, **{k: _converteer(k, v) for k, v in overrides.items()})

    # ---- afgeleide eigenschappen ----------------------------------------- #
    @property
    def heeft_basis(self) -> bool:
        return self.soort == PatroonSoort.AFGELEID and (
            self.basis_account_id is not None or self.basis_group_id is not None)

    def termijnmaanden(self) -> tuple[int, ...]:
        if self.betaalmaanden:
            return tuple(sorted(self.betaalmaanden))
        return TERMIJNMAANDEN[self.frequentie or Frequentie.MAAND]

    def fouten(self) -> list[str]:
        """Validatie; lege lijst = geldig."""
        f: list[str] = []
        if self.betaaldag is not None and not 1 <= self.betaaldag <= 31:
            f.append("betaaldag moet 1..31 zijn")
        if self.betaalmaanden is not None and any(not 1 <= m <= 12 for m in self.betaalmaanden):
            f.append("betaalmaanden moeten 1..12 zijn")
        if self.vertraging_dagen < 0 or self.vertraging_maanden < 0:
            f.append("vertraging mag niet negatief zijn")
        if self.btw_pct < 0:
            f.append("btw_pct mag niet negatief zijn")
        if self.soort == PatroonSoort.PROFIEL:
            if not self.maandprofiel:
                f.append("PROFIEL vereist een maandprofiel")
            elif any(x < 0 for x in self.maandprofiel):
                f.append("maandprofiel bevat een negatieve fractie")
            elif sum(self.maandprofiel, NUL) != 1:
                f.append(f"som van het maandprofiel is {sum(self.maandprofiel, NUL)}, moet 1 zijn")
        if self.soort == PatroonSoort.EENMALIG and not self.betaalmaanden:
            f.append("EENMALIG vereist betaalmaanden (de eerste wordt gebruikt)")
        if self.soort == PatroonSoort.VOORSCHOT_MET_AFREKENING:
            if self.afrekenmaand is not None and not 1 <= self.afrekenmaand <= 12:
                f.append("afrekenmaand moet 1..12 zijn")
            if self.voorschot_termijnbedrag is not None and self.voorschot_termijnbedrag < 0:
                f.append("voorschot_termijnbedrag is een positief bedrag")
        if self.soort == PatroonSoort.AFGELEID:
            if self.basis_account_id is not None and self.basis_group_id is not None:
                f.append("AFGELEID: kies basisrekening óf basisverdichting, niet beide")
            if self.heeft_basis and self.basis_pct is None:
                f.append("AFGELEID met basis vereist basis_pct")
            if self.basis_pct is not None and not self.heeft_basis:
                f.append("AFGELEID met basis_pct vereist een basisrekening of -verdichting")
        return f


def _profiel(v) -> tuple[Decimal, ...] | None:
    if v is None:
        return None
    if isinstance(v, Mapping):
        uit = [NUL] * 12
        for k, x in v.items():
            m = int(k)
            if not 1 <= m <= 12:
                raise ValueError(f"maandprofiel: ongeldige maand {k}")
            uit[m - 1] = decimaal(x)
        return tuple(uit)
    t = tuple(decimaal(x) for x in v)
    if len(t) != 12:
        raise ValueError("maandprofiel als lijst moet 12 waarden hebben")
    return t


_CONVERTERS = {
    "soort": PatroonSoort,
    "frequentie": lambda v: None if v is None else Frequentie(v),
    "betaalmaanden": lambda v: None if v is None else tuple(int(x) for x in v),
    "maandprofiel": _profiel,
    "btw_pct": lambda v: NUL if v is None else decimaal(v),
    "btw_afdracht": bool,
    "basis_pct": lambda v: None if v is None else decimaal(v),
    "voorschot_termijnbedrag": lambda v: None if v is None else decimaal(v),
    "vertraging_dagen": lambda v: int(v or 0),
    "vertraging_maanden": lambda v: int(v or 0),
}


def _converteer(k: str, v):
    if k in _CONVERTERS:
        return _CONVERTERS[k](v)
    if k in ("betaaldag", "afrekenmaand", "afreken_vertraging_maanden", "basis_account_id",
             "basis_group_id", "id"):
        return None if v is None else int(v)
    return v


_VELDEN = {f.name for f in fields(Patroon)}
_OVERRIDEBAAR = _VELDEN - {"id", "code", "soort"}

# Systeemdefault als er geen (geldige) toewijzing is.
STANDAARD_PATROON = Patroon(soort=PatroonSoort.GELIJK_MAAND, code="GELIJK_MAAND")


# --------------------------------------------------------------------------- #
# Invoer
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Lijn:
    """Begrotingsregel met context voor de resolver en de maandbedragen (Futuro-teken:
    baten +, lasten −).

    group_pad: verdichtingen van de wortel tot en met de directe verdichting van de rekening.
    org_pad:   org-eenheden van de wortel tot en met de eenheid van de regel.
    """
    id: int
    schema_id: int
    account_id: int
    account_type: AccountType
    group_pad: tuple[int, ...]
    org_pad: tuple[int, ...]
    bedragen: Mapping[Periode, Decimal] = field(default_factory=dict)
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    looncomponent_code: str | None = None

    @property
    def org_unit_id(self) -> int:
        return self.org_pad[-1]

    @property
    def dimensiesleutel(self) -> tuple:
        """Sleutel waarop AFGELEID-patronen hun basis zoeken: zelfde eenheid en dimensies."""
        return (self.org_unit_id, self.kostendrager_value_id, self.subsidie_value_id)


@dataclass(frozen=True)
class Toewijzing:
    """Patroontoewijzing. `vanaf`/`tot` zijn inclusief; None = onbegrensd."""
    id: int
    patroon_id: int
    schema_id: int
    account_id: int | None = None
    account_group_id: int | None = None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    looncomponent_code: str | None = None
    vanaf: Periode | None = None
    tot: Periode | None = None
    overrides: Mapping[str, Any] | None = None
    extra_score: int = 0            # voorrang, bv. +100000 voor een patroonwissel uit een scenario

    def __post_init__(self):
        if (self.account_id is None) == (self.account_group_id is None):
            raise ValueError(f"toewijzing {self.id}: precies één van account_id/account_group_id")

    def geldig_in(self, periode: Periode) -> bool:
        return (self.vanaf is None or periode >= self.vanaf) and (self.tot is None or periode <= self.tot)


@dataclass(frozen=True)
class Investering:
    """Investering = kasuitgave in de aanschafmaand (afschrijving is niet-kas). `bedrag` positief."""
    id: int
    org_unit_id: int
    account_id: int | None          # activarekening van de activagroep
    bedrag: Decimal
    aanschaf: Periode
    status: InvestmentStatus = InvestmentStatus.CONCEPT


# --------------------------------------------------------------------------- #
# Uitvoer
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Kasstroom:
    """Eén kasstroom (+ = ontvangst, − = uitgave), herleidbaar naar zijn herkomst.

    herkomst_id: id van de begrotingsregel (BEGROTING/AFGELEID) of investering (INVESTERING).
    periode:     de begrotingsperiode waar de stroom uit voortkomt.
    detail:      fijnere aanduiding, bv. 'voorschot', 'afrekening', 'btw-afdracht'.
    """
    datum: date
    bedrag: Decimal
    herkomst: Herkomst
    herkomst_id: int | None
    account_id: int | None
    org_unit_id: int | None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    periode: Periode | None = None
    patroon_id: int | None = None
    toewijzing_id: int | None = None
    detail: str = ""
