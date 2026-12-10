"""AFAS-rijen omzetten naar Klepsy-invoer (puur, geen DB of HTTP).

De GetConnectors worden door de klant in AFAS Profit ingericht; hun veld-id's verschillen per
omgeving. Daarom vertaalt een **veldtoewijzing** (Klepsy-veld -> AFAS-veld-id) de rijen naar
de canonieke kolommen van de bestaande imports (`administratie.valideer_grootboek` /
`valideer_open_posten`), zodat dezelfde validatie en natuurlijke sleutels gelden.

Bank uit de administratie (kasbasis): elke regel in een **bankdagboek** die niet op de
grootboekrekening van de bank zelf staat, is de tegenboeking van een bankmutatie. De
bankmutatie krijgt het tegengestelde bedrag (tegenboeking credit 100 = ontvangst +100) en
wordt meteen geclassificeerd op die rekening × kostenplaats — tenzij de rekening een
**doorgeefrekening** is (te rubriceren, kruisposten, debiteuren/crediteuren): dan blijft
de mutatie ongeclassificeerd en zoekt de matching (open post via factuurnummer/relatie,
verplichting, regels) de bestemming.
"""
from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable, Mapping

from .administratie import GrootboekRij
from .tabel import Rij, datum

# Klepsy-veld -> (verplicht, omschrijving, aliassen voor het voorstel uit de AFAS-metainfo)
GROOTBOEK_VELDEN: dict[str, tuple[bool, str, tuple[str, ...]]] = {
    "boekjaar": (False, "Boekjaar", ("boekjaar", "jaar")),
    "periode": (False, "Periode (0 = beginbalans)", ("periode",)),
    "dagboek": (True, "Dagboek (code)", ("dagboek", "dagboekcode", "journal")),
    "boekstuk": (True, "Boekstuknummer", ("boekstuknummer", "boekstuk", "nummer_boekstuk")),
    "regel": (False, "Regelnummer / volgnummer binnen het boekstuk", ("volgnummer", "regelnummer", "regel")),
    "boekdatum": (True, "Boekdatum", ("boekdatum", "datum_boeking", "datum")),
    "grootboek": (True, "Grootboekrekening (nummer)", ("rekeningnummer", "rekening", "grootboekrekening", "grootboek")),
    "debet": (False, "Bedrag debet", ("bedrag_debet", "debet")),
    "credit": (False, "Bedrag credit", ("bedrag_credit", "credit")),
    "bedrag": (False, "Bedrag (debet +), alternatief voor debet/credit", ("bedrag", "saldo")),
    "omschrijving": (False, "Omschrijving boeking", ("omschrijving_boeking", "omschrijving")),
    "kostenplaats": (False, "Kostenplaats (code)", ("kostenplaats", "kostenplaatscode")),
    "kostendrager": (False, "Kostendrager (code)", ("kostendrager", "kostendragercode")),
    "relatie": (False, "Naam relatie", ("naam_relatie", "relatienaam", "relatie", "naam")),
    "factuurnummer": (False, "Factuurnummer", ("factuurnummer", "factuur")),
    "tegenrekening_iban": (False, "IBAN tegenrekening (bankregel)", ("iban", "tegenrekening", "iban_tegenrekening")),
}

OPEN_POST_VELDEN: dict[str, tuple[bool, str, tuple[str, ...]]] = {
    "relatie_code": (False, "Relatienummer", ("relatienummer", "debiteurnummer", "crediteurnummer", "nummer")),
    "relatie_naam": (False, "Naam relatie", ("naam_relatie", "relatienaam", "naam")),
    "factuurnummer": (True, "Factuurnummer", ("factuurnummer", "factuur")),
    "factuurdatum": (False, "Factuurdatum", ("factuurdatum", "datum_factuur", "datum")),
    "vervaldatum": (False, "Vervaldatum", ("vervaldatum", "vervaldag")),
    "bedrag_open": (True, "Openstaand bedrag", ("openstaand", "openstaand_bedrag", "saldo", "bedrag_open")),
    "grootboek": (False, "Grootboekrekening van de factuur (opbrengst/kosten)", ("rekeningnummer", "grootboekrekening")),
    "kostenplaats": (False, "Kostenplaats (code)", ("kostenplaats",)),
    "kostendrager": (False, "Kostendrager (code)", ("kostendrager",)),
}


def _norm(s: str) -> str:
    return "".join(c if c.isalnum() else "_" for c in (s or "").strip().lower()).strip("_")


def stel_voor(spec: Mapping[str, tuple[bool, str, tuple[str, ...]]], velden: Iterable[Mapping]) -> dict[str, str]:
    """Voorstel voor de veldtoewijzing uit de AFAS-metainfo (id + label); eerste alias die past."""
    beschikbaar = [(v.get("id"), _norm(v.get("id", "")), _norm(v.get("label", ""))) for v in velden if v.get("id")]
    uit: dict[str, str] = {}
    for klepsy, (_, _, aliassen) in spec.items():
        for alias in aliassen:
            treffer = next((vid for vid, nid, nlab in beschikbaar if alias in (nid, nlab)), None)
            if treffer and treffer not in uit.values():
                uit[klepsy] = treffer
                break
    return uit


def ontbrekend(spec: Mapping[str, tuple[bool, str, tuple[str, ...]]], toewijzing: Mapping[str, str],
               velden: Iterable[Mapping] | None = None) -> list[str]:
    """Verplichte Klepsy-velden zonder toewijzing, en toegewezen AFAS-velden die de connector niet heeft."""
    fout = [f"{k} ({spec[k][1]}) is niet toegewezen" for k, (verplicht, _, _) in spec.items()
            if verplicht and not toewijzing.get(k)]
    if spec is GROOTBOEK_VELDEN and not (toewijzing.get("bedrag") or (toewijzing.get("debet") and toewijzing.get("credit"))):
        fout.append("wijs 'bedrag' toe, of zowel 'debet' als 'credit'")
    if velden is not None:
        ids = {v.get("id") for v in velden}
        fout += [f"{k}: AFAS-veld '{v}' bestaat niet in de connector" for k, v in toewijzing.items() if v and v not in ids]
    return fout


def _waarde(v):
    """AFAS-datums ('2026-03-15T00:00:00Z') naar date; overige waarden ongewijzigd."""
    if isinstance(v, str) and len(v) >= 19 and v[4] == "-" and v[10] == "T":
        return date.fromisoformat(v[:10])
    return v


def naar_rijen(rows: Iterable[Mapping], toewijzing: Mapping[str, str], vast: Mapping[str, object] | None = None
               ) -> list[Rij]:
    """AFAS-rijen -> Rij's met Klepsy-kolomnamen (regelnummer = volgnummer in het antwoord)."""
    uit = []
    for i, row in enumerate(rows, start=1):
        w = {k: _waarde(row.get(v)) for k, v in toewijzing.items() if v}
        uit.append(Rij(i, {**w, **(vast or {})}))
    return uit


# --------------------------------------------------------------------------- #
# Grootboek: aanvullende gegevens per regel (niet in GrootboekRij)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Extra:
    boekjaar: int
    periode: int | None
    regel: str | None
    factuurnummer: str | None
    tegenrekening_iban: str | None


def extra_per_regel(rijen: Iterable[Rij]) -> dict[int, Extra]:
    uit = {}
    for r in rijen:
        w = r.waarden
        try:
            bd = datum(w.get("boekdatum"))
        except ValueError:
            bd = None
        jaar = _int(w.get("boekjaar")) or (bd.year if bd else 0)
        uit[r.regelnummer] = Extra(jaar, _int(w.get("periode")), _str(w.get("regel")), _str(w.get("factuurnummer")),
                                   (_str(w.get("tegenrekening_iban")) or "").replace(" ", "").upper() or None)
    return uit


def _int(v) -> int | None:
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _str(v) -> str | None:
    s = str(v).strip() if v is not None else ""
    return s or None


def is_beginbalans(e: Extra) -> bool:
    return e.periode == 0


# --------------------------------------------------------------------------- #
# Bank uit de bankdagboeken
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class BankRegel:
    dagboek: str
    sleutel: str                   # stabiel per AFAS-regel -> BankMutatie.referentie (dedup/upsert)
    boekdatum: date
    bedrag: Decimal                # kasstroomteken: + = ontvangst
    omschrijving: str | None
    tegenpartij_naam: str | None
    tegenrekening_iban: str | None
    account_id: int | None         # None = doorgeefrekening -> matching
    org_unit_id: int | None
    kostendrager_value_id: int | None
    subsidie_value_id: int | None


def bankregels(regels: Iterable[GrootboekRij], extra: Mapping[int, Extra], bankdagboeken: Mapping[str, int],
               doorgeef: set[int], liquide: set[int]) -> tuple[list[BankRegel], dict[str, int]]:
    """bankdagboeken: dagboekcode -> grootboekrekening (account_id) van die bank.
    -> (bankregels, tellers). Regels op de bankrekening zelf zijn de spiegelkant en vervallen;
    regels op een andere liquide rekening zijn interne overboekingen (tellen niet als kasstroom
    van de organisatie, de andere bank boekt de tegenkant)."""
    uit: list[BankRegel] = []
    tel = Counter()
    gezien: Counter = Counter()
    for r in regels:
        if r.dagboek not in bankdagboeken:
            continue
        e = extra[r.regel]
        if is_beginbalans(e) or r.account_id == bankdagboeken[r.dagboek]:
            continue
        if r.account_id in liquide:
            tel["intern"] += 1
            continue
        if e.regel:
            basis = f"afas:{r.dagboek}:{e.boekjaar}:{r.boekstuk}:{e.regel}"
        else:  # geen regelnummer in de connector: inhoudelijke sleutel + volgnummer bij gelijke regels
            h = hashlib.sha256(f"{r.boekdatum}|{r.account_id}|{r.bedrag}|{r.omschrijving}|{r.org_unit_id}".encode()
                               ).hexdigest()[:16]
            basis = f"afas:{r.dagboek}:{e.boekjaar}:{r.boekstuk}:{h}"
        gezien[basis] += 1
        sleutel = basis if gezien[basis] == 1 else f"{basis}#{gezien[basis]}"
        door = r.account_id in doorgeef
        tel["doorgeef" if door else "geboekt"] += 1
        omschrijving = r.omschrijving
        if e.factuurnummer and e.factuurnummer not in (omschrijving or ""):
            omschrijving = f"{omschrijving or ''} factuur {e.factuurnummer}".strip()
        uit.append(BankRegel(r.dagboek, sleutel[:140], r.boekdatum, -r.bedrag, omschrijving, r.relatie,
                             e.tegenrekening_iban, None if door else r.account_id,
                             None if door else r.org_unit_id, None if door else r.kostendrager_value_id,
                             None if door else r.subsidie_value_id))
    return uit, dict(tel)


def banksaldi(regels: Iterable[GrootboekRij], extra: Mapping[int, Extra], bank_accounts: set[int], vanaf: date
              ) -> tuple[dict[int, tuple[date, Decimal]], list[str]]:
    """Saldo per bank-grootboekrekening = beginbalans (periode 0) + mutaties van het laatste boekjaar
    met een beginbalans, op de laatste boekdatum. Alleen als de opgehaalde periode het hele jaar dekt."""
    per: dict[int, list[tuple[GrootboekRij, Extra]]] = defaultdict(list)
    for r in regels:
        if r.account_id in bank_accounts:
            per[r.account_id].append((r, extra[r.regel]))
    uit, meldingen = {}, []
    for acc in sorted(bank_accounts):
        rr = per.get(acc, [])
        jaren = [e.boekjaar for _, e in rr if is_beginbalans(e)]
        if not jaren:
            meldingen.append(f"rekening #{acc}: geen beginbalans (periode 0) opgehaald; saldo niet afgeleid")
            continue
        jaar = max(jaren)
        if vanaf > date(jaar, 1, 1):
            meldingen.append(f"rekening #{acc}: ophalen begint na 1-1-{jaar}; saldo niet afgeleid")
            continue
        regels_jaar = [r for r, e in rr if e.boekjaar == jaar]
        saldo = sum((r.bedrag for r in regels_jaar), Decimal(0))
        laatste = max(r.boekdatum for r in regels_jaar)
        uit[acc] = (laatste, saldo)
    return uit, meldingen


def beginbalans(regels: Iterable[GrootboekRij], extra: Mapping[int, Extra]
                ) -> dict[int, dict[tuple[int, int | None], Decimal]]:
    """{jaar: {(account_id, org_unit_id): bedrag}} uit de periode-0-regels (voor de kengetallen)."""
    uit: dict[int, dict[tuple[int, int | None], Decimal]] = defaultdict(lambda: defaultdict(Decimal))
    for r in regels:
        e = extra[r.regel]
        if is_beginbalans(e):
            uit[e.boekjaar][(r.account_id, r.org_unit_id)] += r.bedrag
    return {j: dict(v) for j, v in uit.items()}
