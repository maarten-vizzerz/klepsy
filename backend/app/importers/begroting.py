"""Begrotingsimport in het uitwisselformaat (ONTWERP §5.1) — natuurlijke sleutels, nooit id's.

Kolommen: schema, grootboek, kostenplaats, kostendrager, subsidie, jaar, maand, bedrag,
looncomponent (optioneel). Leeg `maand` = jaarbedrag, gelijk verdeeld over 12 maanden
(restcent in december). Bedragen met Futuro-teken: baten +, lasten −. Decimalen met punt of
komma ("12500.00", "12.500,00", "-1250,5").

`valideer()` is puur (geen DB): de router levert de sleutelverzamelingen aan.
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from ..engines.geld import NUL, verdeel
from .tabel import Rij

VERPLICHT = {"schema", "grootboek", "kostenplaats", "jaar", "bedrag"}

# Wat er met onbekende sleutels gebeurt
WEIGEREN = "weigeren"      # niets importeren zolang er fouten zijn
OVERSLAAN = "overslaan"    # foute regels overslaan, de rest importeren
AANMAKEN = "aanmaken"      # onbekende dimensiewaarden aanmaken (overige fouten: overslaan)


@dataclass(frozen=True)
class Sleutels:
    """Bestaande natuurlijke sleutels -> id."""
    schemas: dict[str, int]                         # rekeningschema.code
    rekeningen: dict[tuple[int, str], int]          # (schema_id, account.nummer)
    kostenplaatsen: dict[str, int]                  # org_unit.code
    kostendragers: dict[str, int] = field(default_factory=dict)   # dimension_value.code
    subsidies: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Fout:
    regel: int
    kolom: str
    waarde: str
    tekst: str
    voorstel: str          # aanmaken / koppelen / overslaan / corrigeren


@dataclass(frozen=True)
class RegelSleutel:
    org_unit_id: int
    account_id: int
    kostendrager: str | None         # code; id wordt na eventueel aanmaken bepaald
    subsidie: str | None
    looncomponent: str | None


@dataclass
class Uitkomst:
    """Bedragen per regel en periode, plus fouten. `nieuwe_*` = aan te maken dimensiecodes."""
    bedragen: dict[RegelSleutel, dict[tuple[int, int], Decimal]]
    fouten: list[Fout]
    nieuwe_kostendragers: set[str]
    nieuwe_subsidies: set[str]
    regels_gelezen: int
    regels_overgeslagen: int

    @property
    def aantal_bedragen(self) -> int:
        return sum(len(v) for v in self.bedragen.values())


def bedrag(v) -> Decimal:
    """Excel-getal of tekst met punt/komma naar Decimal."""
    if isinstance(v, (int, Decimal)):
        return Decimal(v)
    if isinstance(v, float):
        return Decimal(str(v))
    s = str(v).strip().replace("€", "").replace(" ", "")
    if not s:
        raise InvalidOperation
    if "," in s and "." in s:          # 12.500,00 of 12,500.00 -> laatste scheidingsteken is decimaal
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    if not re.fullmatch(r"[-+]?\d+(\.\d+)?", s):
        raise InvalidOperation
    return Decimal(s)


def _tekst(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _geheel(v) -> int:
    s = _tekst(v)
    if not re.fullmatch(r"\d+", s):
        raise ValueError
    return int(s)


def valideer(rijen: list[Rij], sleutels: Sleutels, *, onbekend: str = WEIGEREN,
             jaren: range | None = None) -> Uitkomst:
    fouten: list[Fout] = []
    bedragen: dict[RegelSleutel, dict[tuple[int, int], Decimal]] = defaultdict(lambda: defaultdict(lambda: NUL))
    nieuwe_kd: set[str] = set()
    nieuwe_sub: set[str] = set()
    overgeslagen = 0

    for rij in rijen:
        w = rij.waarden
        eigen: list[Fout] = []

        def fout(kolom, tekst, voorstel="corrigeren"):
            eigen.append(Fout(rij.regelnummer, kolom, _tekst(w.get(kolom)), tekst, voorstel))

        schema_code = _tekst(w.get("schema"))
        schema_id = sleutels.schemas.get(schema_code)
        if schema_id is None:
            fout("schema", f"onbekend rekeningschema '{schema_code}'", "koppelen")
        account_id = None
        if schema_id is not None:
            nummer = _tekst(w.get("grootboek"))
            account_id = sleutels.rekeningen.get((schema_id, nummer))
            if account_id is None:
                fout("grootboek", f"grootboekrekening '{nummer}' bestaat niet in schema {schema_code}",
                     "aanmaken in het rekeningschema, of koppelen")
        kp = _tekst(w.get("kostenplaats"))
        org_id = sleutels.kostenplaatsen.get(kp)
        if org_id is None:
            fout("kostenplaats", f"onbekende kostenplaats '{kp}'", "aanmaken in de org-boom, of koppelen")

        dims: dict[str, str | None] = {}
        for kolom, bestaand, nieuw in (("kostendrager", sleutels.kostendragers, nieuwe_kd),
                                        ("subsidie", sleutels.subsidies, nieuwe_sub)):
            code = _tekst(w.get(kolom)) or None
            dims[kolom] = code
            if code and code not in bestaand:
                if onbekend == AANMAKEN:
                    nieuw.add(code)
                else:
                    fout(kolom, f"onbekende {kolom} '{code}'", "aanmaken")

        try:
            jaar = _geheel(w.get("jaar"))
            if jaren is not None and jaar not in jaren:
                fout("jaar", f"jaar {jaar} valt buiten de begrotingsversie ({jaren.start}–{jaren.stop - 1})",
                     "overslaan")
        except ValueError:
            jaar = None
            fout("jaar", "geen geldig jaar")
        maand = None
        if _tekst(w.get("maand")):
            try:
                maand = _geheel(w.get("maand"))
                if not 1 <= maand <= 12:
                    raise ValueError
            except ValueError:
                fout("maand", "maand moet 1..12 zijn (of leeg voor een jaarbedrag)")
        try:
            b = bedrag(w.get("bedrag"))
        except (InvalidOperation, ValueError):
            b = None
            fout("bedrag", "geen geldig bedrag")

        if eigen:
            fouten.extend(eigen)
            overgeslagen += 1
            continue

        sleutel = RegelSleutel(org_id, account_id, dims["kostendrager"], dims["subsidie"],
                               _tekst(w.get("looncomponent")).upper() or None)
        if maand is None:
            for m, deel in zip(range(1, 13), verdeel(b, [1] * 12)):
                bedragen[sleutel][(jaar, m)] += deel
        else:
            bedragen[sleutel][(jaar, maand)] += b

    if onbekend == WEIGEREN and fouten:
        overgeslagen = len(rijen)
    return Uitkomst({k: dict(v) for k, v in bedragen.items()}, fouten, nieuwe_kd, nieuwe_sub,
                    len(rijen), overgeslagen)
