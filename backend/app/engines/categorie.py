"""Kasstroomcategorie per rekening (ONTWERP §3.2): toewijzing op verdichting of rekening, de
meest specifieke wint (rekening +1000, verdichting +10 per niveau). Geen org-dimensie.
Gelijke score -> melding, geen stille keuze; geen toewijzing -> None (ongecategoriseerd)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .typen import CONFLICT, Melding


@dataclass(frozen=True)
class CategorieToewijzing:
    id: int
    categorie_id: int
    schema_id: int
    account_id: int | None = None
    account_group_id: int | None = None


@dataclass(frozen=True)
class Rekening:
    id: int
    schema_id: int
    group_pad: tuple[int, ...]


def _score(t: CategorieToewijzing, r: Rekening) -> int | None:
    if t.schema_id != r.schema_id:
        return None
    if t.account_id is not None:
        return 1000 if t.account_id == r.id else None
    if t.account_group_id in r.group_pad:
        return 10 * (r.group_pad.index(t.account_group_id) + 1)
    return None


def categorie_per_rekening(rekeningen: Iterable[Rekening], toewijzingen: Iterable[CategorieToewijzing]
                           ) -> tuple[dict[int, int | None], list[Melding]]:
    tw = list(toewijzingen)
    uit: dict[int, int | None] = {}
    meldingen: list[Melding] = []
    for r in rekeningen:
        scores = sorted(((s, t) for t in tw if (s := _score(t, r)) is not None), key=lambda x: (-x[0], x[1].id))
        if not scores:
            uit[r.id] = None
            continue
        top = [t for s, t in scores if s == scores[0][0]]
        if len({t.categorie_id for t in top}) > 1:
            uit[r.id] = None
            meldingen.append(Melding(CONFLICT, f"rekening {r.id}: categorietoewijzingen "
                                               f"{', '.join(f'#{t.id}' for t in top)} hebben dezelfde score",
                                     toewijzing_ids=tuple(t.id for t in top)))
        else:
            uit[r.id] = top[0].categorie_id
    return uit, meldingen
