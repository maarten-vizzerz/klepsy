"""Scenario's (ONTWERP §3.2 `scenario`/`scenario_mutatie`): mutaties op de basisprognose.

Een scenario grijpt in op de begrotingsregels *vóór* de kasstroomgenerator, zodat patronen en
afgeleide stromen (premies, btw) vanzelf meebewegen:

- PERCENTAGE  — bedragen van passende regels × (1 + pct) in de begrotingsperioden vanaf..tot.
- BEDRAG      — vast bedrag per maand vanaf..tot (met kasstroomteken: lasten −) op de
                rekening × eenheid, als extra (synthetische) begrotingsregel; de stromen krijgen
                herkomst SCENARIO.
- PATROONWISSEL — extra patroontoewijzing met voorrang (extra_score) op het bereik.

Bereik: rekening óf verdichting (alles eronder) × org-eenheid (incl. alles eronder; leeg = hele
organisatie) × periode (vanaf/tot inclusief; leeg = onbegrensd).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Iterable, Mapping

from ..enums import AccountType, Herkomst, ScenarioMutatieSoort
from .geld import rond
from .kalender import Periode, plus_maanden
from .typen import Kasstroom, Lijn, Toewijzing

VOORRANG = 100_000


@dataclass(frozen=True)
class Mutatie:
    id: int
    soort: ScenarioMutatieSoort
    account_id: int | None = None
    account_group_id: int | None = None
    org_unit_id: int | None = None
    vanaf: Periode | None = None
    tot: Periode | None = None
    percentage: Decimal | None = None
    bedrag: Decimal | None = None
    patroon_id: int | None = None


@dataclass(frozen=True)
class RekeningInfo:
    schema_id: int
    account_type: AccountType
    group_pad: tuple[int, ...]


def _in_bereik(m: Mutatie, lijn: Lijn) -> bool:
    if m.account_id is not None and m.account_id != lijn.account_id:
        return False
    if m.account_group_id is not None and m.account_group_id not in lijn.group_pad:
        return False
    return m.org_unit_id is None or m.org_unit_id in lijn.org_pad


def _in_periode(m: Mutatie, p: Periode) -> bool:
    return (m.vanaf is None or p >= m.vanaf) and (m.tot is None or p <= m.tot)


def pas_toe(lijnen: Iterable[Lijn], mutaties: Iterable[Mutatie], rekeningen: Mapping[int, RekeningInfo],
            groep_schema: Mapping[int, int], org_paden: Mapping[int, tuple[int, ...]], root_org: int,
            horizon: tuple[Periode, Periode]) -> tuple[list[Lijn], list[Toewijzing], dict[int, int]]:
    """-> (aangepaste + synthetische regels, extra toewijzingen, {synthetische lijn-id: mutatie-id})."""
    muts = list(mutaties)
    uit = []
    for lijn in lijnen:
        factoren = [m for m in muts if m.soort == ScenarioMutatieSoort.PERCENTAGE and m.percentage is not None
                    and _in_bereik(m, lijn)]
        if factoren:
            nieuw = {}
            for p, b in lijn.bedragen.items():
                for m in factoren:
                    if _in_periode(m, p):
                        b = b * (Decimal(1) + m.percentage)
                nieuw[p] = rond(b)
            lijn = replace(lijn, bedragen=nieuw)
        uit.append(lijn)

    synthetisch: dict[int, int] = {}
    extra: list[Toewijzing] = []
    for m in muts:
        if m.soort == ScenarioMutatieSoort.BEDRAG and m.bedrag and m.account_id in rekeningen:
            info = rekeningen[m.account_id]
            org = m.org_unit_id or root_org
            van = m.vanaf or horizon[0]
            tot = m.tot or horizon[1]
            bedragen, p = {}, van
            while p <= tot:
                bedragen[p] = rond(m.bedrag)
                p = plus_maanden(p, 1)
            lid = -m.id
            synthetisch[lid] = m.id
            uit.append(Lijn(lid, info.schema_id, m.account_id, info.account_type, info.group_pad,
                            org_paden.get(org, (org,)), bedragen))
        elif m.soort == ScenarioMutatieSoort.PATROONWISSEL and m.patroon_id is not None:
            schema = rekeningen[m.account_id].schema_id if m.account_id in rekeningen else groep_schema.get(m.account_group_id)
            if schema is None:
                continue
            extra.append(Toewijzing(id=-m.id, patroon_id=m.patroon_id, schema_id=schema, account_id=m.account_id,
                                    account_group_id=None if m.account_id else m.account_group_id,
                                    org_unit_id=m.org_unit_id, vanaf=m.vanaf, tot=m.tot, extra_score=VOORRANG))
    return uit, extra, synthetisch


def markeer_scenario(stromen: Iterable[Kasstroom], synthetisch: Mapping[int, int]) -> list[Kasstroom]:
    """Stromen uit synthetische regels krijgen herkomst SCENARIO met de mutatie als herkomst_id."""
    return [replace(k, herkomst=Herkomst.SCENARIO, herkomst_id=synthetisch[k.herkomst_id])
            if k.herkomst_id in synthetisch and k.herkomst in (Herkomst.BEGROTING, Herkomst.AFGELEID) else k
            for k in stromen]
