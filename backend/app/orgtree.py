"""Overerving in de organisatieboom: de bekostigingssystematiek van een eenheid is de eigen
waarde, of anders die van de dichtstbijzijnde bovenliggende eenheid die er een heeft."""
from __future__ import annotations

from typing import Iterable

GEEN = "GEEN"


def _waarde(x) -> str | None:
    if x is None:
        return None
    return getattr(x, "value", x)


def effectieve_systematiek(units: Iterable) -> dict[int, str]:
    """{unit_id: systematiek-code} voor alle meegegeven eenheden. `units` zijn objecten met
    id, parent_id en bekostigingssystematiek (enum, str of None). Nergens in de keten iets
    ingesteld (of de ouder ontbreekt) -> GEEN. Bestand tegen cycli."""
    by_id = {u.id: u for u in units}
    uit: dict[int, str] = {}

    def los_op(uid: int) -> str:
        pad: list[int] = []
        cur = uid
        while True:
            if cur in uit:
                res = uit[cur]
                break
            u = by_id.get(cur)
            if u is None or cur in pad:
                res = GEEN
                break
            pad.append(cur)
            eigen = _waarde(u.bekostigingssystematiek)
            if eigen is not None:
                res = eigen
                break
            if u.parent_id is None:
                res = GEEN
                break
            cur = u.parent_id
        for p in pad:
            uit[p] = res
        return res

    for uid in by_id:
        los_op(uid)
    return uit
