"""Matching en classificatie van bankmutaties (ONTWERP §4.6). Volgorde, eerste treffer wint:

1. **Open post** — zelfde bedrag (±0,01) en richting (debiteur = ontvangst), plus bewijs:
   factuurnummer in omschrijving/referentie (+3) en/of relatienaam in de tegenpartij (+1).
   Score ≥ 1 vereist; elke open post wordt hooguit één keer gematcht (hoogste score eerst).
2. **Verplichting** — tegenrekening-IBAN gelijk aan die van het contract en bedrag binnen de
   tolerantie van het termijnbedrag (default max(€ 1, 5 %) — ruimte voor indexatie).
3. **Grootboek** — een tegenboeking in de grootboekmutaties: bedrag = −bankbedrag (D = +),
   niet op een liquide-middelenrekening, boekdatum gelijk (anders ±3 dagen, mits uniek).
4. **Classificatieregel** — op volgorde van prioriteit (laag eerst): bankrekening, tegenrekening,
   tegenpartij bevat (hoofdletterongevoelig), omschrijving (regex), bedragsbereik.
5. Anders ONBEKEND -> werklijst.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable

from ..enums import ClassificatieBron, OpenPostSoort

CENT = Decimal("0.01")


@dataclass(frozen=True)
class Mutatie:
    id: int
    bankrekening_id: int
    datum: date
    bedrag: Decimal
    tegenrekening_iban: str | None = None
    tegenpartij_naam: str | None = None
    omschrijving: str | None = None
    referentie: str | None = None


@dataclass(frozen=True)
class OpenPostM:
    id: int
    soort: OpenPostSoort
    bedrag_open: Decimal
    factuurnummer: str | None
    relatie_naam: str | None
    account_id: int | None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None


@dataclass(frozen=True)
class ContractM:
    id: int
    iban: str | None
    termijnbedrag: Decimal
    account_id: int
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None


@dataclass(frozen=True)
class GrootboekM:
    id: int
    datum: date
    bedrag: Decimal               # D = +
    account_id: int
    is_liquide: bool = False
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None


@dataclass(frozen=True)
class Regel:
    id: int
    prioriteit: int
    account_id: int | None
    bankrekening_id: int | None = None
    tegenrekening_iban: str | None = None
    tegenpartij_bevat: str | None = None
    omschrijving_regex: str | None = None
    bedrag_min: Decimal | None = None
    bedrag_max: Decimal | None = None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None


@dataclass(frozen=True)
class Classificatie:
    mutatie_id: int
    bron: ClassificatieBron
    account_id: int | None = None
    org_unit_id: int | None = None
    kostendrager_value_id: int | None = None
    subsidie_value_id: int | None = None
    open_post_id: int | None = None
    verplichting_id: int | None = None
    regel_id: int | None = None
    toelichting: str = ""


def _norm(s: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _iban(s: str | None) -> str:
    return re.sub(r"\s+", "", (s or "")).upper()


def _score_open_post(m: Mutatie, p: OpenPostM) -> int:
    richting_ok = (m.bedrag > 0) == (p.soort == OpenPostSoort.DEBITEUR)
    if not richting_ok or abs(abs(m.bedrag) - p.bedrag_open) > CENT:
        return 0
    s = 0
    tekst = _norm(f"{m.omschrijving or ''} {m.referentie or ''}")
    if p.factuurnummer and len(_norm(p.factuurnummer)) >= 3 and _norm(p.factuurnummer) in tekst:
        s += 3
    if p.relatie_naam and m.tegenpartij_naam:
        a, b = _norm(p.relatie_naam), _norm(m.tegenpartij_naam)
        if a and b and (a in b or b in a):
            s += 1
    return s


def _regel_past(r: Regel, m: Mutatie) -> bool:
    if r.bankrekening_id is not None and r.bankrekening_id != m.bankrekening_id:
        return False
    if r.tegenrekening_iban and _iban(r.tegenrekening_iban) != _iban(m.tegenrekening_iban):
        return False
    if r.tegenpartij_bevat and r.tegenpartij_bevat.lower() not in (m.tegenpartij_naam or "").lower():
        return False
    if r.omschrijving_regex:
        try:
            if not re.search(r.omschrijving_regex, m.omschrijving or "", re.IGNORECASE):
                return False
        except re.error:
            return False
    if r.bedrag_min is not None and m.bedrag < r.bedrag_min:
        return False
    if r.bedrag_max is not None and m.bedrag > r.bedrag_max:
        return False
    return True


def classificeer(mutaties: Iterable[Mutatie], open_posten: Iterable[OpenPostM] = (),
                 contracten: Iterable[ContractM] = (), grootboek: Iterable[GrootboekM] = (),
                 regels: Iterable[Regel] = (), *, contract_tolerantie: Decimal = Decimal("0.05")
                 ) -> list[Classificatie]:
    muts = sorted(mutaties, key=lambda m: (m.datum, m.id))
    posten = list(open_posten)
    regels_ = sorted(regels, key=lambda r: (r.prioriteit, r.id))
    uit: dict[int, Classificatie] = {}

    # 1. open posten: hoogste score eerst, elk paar hooguit één keer
    paren = sorted(((s, m.id, p.id, m, p) for m in muts for p in posten if (s := _score_open_post(m, p)) >= 1),
                   key=lambda x: (-x[0], x[1], x[2]))
    gebruikt_post: set[int] = set()
    for s, _, _, m, p in paren:
        if m.id in uit or p.id in gebruikt_post:
            continue
        gebruikt_post.add(p.id)
        uit[m.id] = Classificatie(m.id, ClassificatieBron.REGEL, p.account_id, p.org_unit_id, p.kostendrager_value_id,
                                  p.subsidie_value_id, open_post_id=p.id,
                                  toelichting=f"open post {p.factuurnummer or p.id} (score {s})")

    # 2. verplichtingen
    for m in muts:
        if m.id in uit or not m.tegenrekening_iban:
            continue
        kand = [c for c in contracten if c.iban and _iban(c.iban) == _iban(m.tegenrekening_iban)
                and abs(abs(m.bedrag) - c.termijnbedrag) <= max(Decimal(1), c.termijnbedrag * contract_tolerantie)]
        if len(kand) == 1:
            c = kand[0]
            uit[m.id] = Classificatie(m.id, ClassificatieBron.REGEL, c.account_id, c.org_unit_id,
                                      c.kostendrager_value_id, c.subsidie_value_id, verplichting_id=c.id,
                                      toelichting=f"verplichting #{c.id}")

    # 3. grootboek: tegenboeking
    gb = [g for g in grootboek if not g.is_liquide]
    gebruikt_gb: set[int] = set()
    for m in muts:
        if m.id in uit:
            continue
        for marge in (0, 3):
            kand = [g for g in gb if g.id not in gebruikt_gb and g.bedrag == -m.bedrag
                    and abs((g.datum - m.datum).days) <= marge]
            if len(kand) == 1:
                g = kand[0]
                gebruikt_gb.add(g.id)
                uit[m.id] = Classificatie(m.id, ClassificatieBron.GROOTBOEK, g.account_id, g.org_unit_id,
                                          g.kostendrager_value_id, g.subsidie_value_id,
                                          toelichting=f"grootboekmutatie #{g.id}")
                break
            if len(kand) > 1:
                break   # niet uniek: niet gokken

    # 4. regels, 5. onbekend
    for m in muts:
        if m.id in uit:
            continue
        r = next((r for r in regels_ if _regel_past(r, m)), None)
        uit[m.id] = Classificatie(m.id, ClassificatieBron.REGEL, r.account_id, r.org_unit_id, r.kostendrager_value_id,
                                  r.subsidie_value_id, regel_id=r.id, toelichting=f"regel #{r.id}") if r \
            else Classificatie(m.id, ClassificatieBron.ONBEKEND)
    return [uit[m.id] for m in muts]
