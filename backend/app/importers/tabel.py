"""Tabellen inlezen uit Excel (.xlsx) of CSV naar rijen met genormaliseerde kolomnamen."""
from __future__ import annotations

import csv
import io
from dataclasses import dataclass


class ImportFout(ValueError):
    """Het bestand als geheel is onleesbaar of mist verplichte kolommen."""


@dataclass(frozen=True)
class Rij:
    regelnummer: int            # regelnummer in het bronbestand (1 = kopregel)
    waarden: dict[str, object]  # kolomnaam (genormaliseerd) -> waarde


def normaliseer(kop) -> str:
    return str(kop or "").strip().lower().replace(" ", "_")


def lees_tabel(data: bytes, bestandsnaam: str, verplicht: set[str]) -> list[Rij]:
    """Lees de eerste sheet (xlsx) of het CSV-bestand. De kopregel is de eerste regel die alle
    verplichte kolommen bevat (zo mogen er titelregels boven staan). Lege regels vervallen."""
    naam = bestandsnaam.lower()
    if naam.endswith((".xlsx", ".xlsm")):
        regels = _xlsx(data)
    elif naam.endswith((".csv", ".txt")):
        regels = _csv(data)
    else:
        raise ImportFout("Onbekend bestandstype; gebruik .xlsx of .csv")

    for i, regel in enumerate(regels):
        koppen = [normaliseer(k) for k in regel]
        if verplicht <= set(koppen):
            break
    else:
        raise ImportFout(f"Kopregel niet gevonden; verplichte kolommen: {', '.join(sorted(verplicht))}")

    rijen = []
    for j, regel in enumerate(regels[i + 1:], start=i + 2):
        waarden = {k: (v.strip() if isinstance(v, str) else v)
                   for k, v in zip(koppen, regel) if k}
        if all(v in (None, "") for v in waarden.values()):
            continue
        rijen.append(Rij(j, waarden))
    return rijen


def _xlsx(data: bytes) -> list[list]:
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ImportFout("Dit is geen leesbaar Excel-bestand (.xlsx)") from None
    return [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]


def _csv(data: bytes) -> list[list]:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            tekst = data.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise ImportFout("CSV-codering niet herkend (gebruik UTF-8)")
    try:
        dialect = csv.Sniffer().sniff(tekst[:4096], delimiters=";,\t")
    except csv.Error:
        dialect = csv.excel
        dialect.delimiter = ";"
    return [list(r) for r in csv.reader(io.StringIO(tekst), dialect)]
