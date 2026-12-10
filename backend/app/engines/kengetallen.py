"""Kengetallen met signaleringswaarden (ONTWERP §6, §7). Alle waarden zijn parameters.

- Liquiditeit (current ratio) = vlottende activa / kortlopende schulden. Geprojecteerd per maand:
  (vlottende activa excl. liquide middelen op de balans + liquide middelen volgens de prognose)
  / kortlopende schulden op de balans. Benadering: vorderingen en kortlopende schulden blijven
  op het balansniveau; de kasstromen veranderen alleen de liquide middelen.
- Solvabiliteit 2 = (eigen vermogen + voorzieningen) / totaal vermogen.
- Normatief publiek eigen vermogen (Inspectie, signaleringswaarde bovenmatig eigen vermogen):
    factor_gebouwen × aanschafwaarde gebouwen × bouwindex
  + boekwaarde overige materiële vaste activa
  + max(risicobuffer_pct × totale baten, risicobuffer_min)
  Publiek eigen vermogen = eigen vermogen − privaat vermogen (parameter).
  Bron: Kamerstukken 35300-VIII-207 e.v.; de Inspectie noemt dit een startpunt voor gesprek,
  geen norm. Standaardwaarden te verifiëren met de actuele publicatie.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from .geld import NUL
from .kalender import Periode

# code: (standaard, omschrijving)
PARAMETERS: dict[str, tuple[Decimal, str]] = {
    "liquiditeit_signaal": (Decimal("0.75"), "Signaleringswaarde liquiditeit (current ratio): signaal als lager"),
    "solvabiliteit2_signaal": (Decimal("0.30"), "Signaleringswaarde solvabiliteit 2: signaal als lager"),
    "factor_gebouwen": (Decimal("0.5"), "Normatief EV: factor op aanschafwaarde gebouwen"),
    "bouwindex": (Decimal("1.27"), "Normatief EV: bouwkostenindex op aanschafwaarde gebouwen (2018 = 1,27)"),
    "risicobuffer_pct": (Decimal("0.05"), "Normatief EV: omvangafhankelijke rekenfactor × totale baten (te verifiëren)"),
    "risicobuffer_min": (Decimal("0"), "Normatief EV: minimale risicobuffer (bv. 250.000 voor samenwerkingsverbanden)"),
    "privaat_vermogen": (Decimal("0"), "Privaat deel van het eigen vermogen (valt buiten de signaleringswaarde)"),
}


def standaard_parameters() -> dict[str, Decimal]:
    return {k: v for k, (v, _) in PARAMETERS.items()}


@dataclass(frozen=True)
class Balans:
    """Balansposten (positief) op de balansdatum."""
    datum_jaar: int
    vlottende_activa_excl_liquide: Decimal
    liquide_middelen: Decimal
    kortlopende_schulden: Decimal
    eigen_vermogen: Decimal
    voorzieningen: Decimal
    totaal_vermogen: Decimal
    aanschafwaarde_gebouwen: Decimal
    boekwaarde_overige_mva: Decimal


@dataclass(frozen=True)
class Signaal:
    code: str
    tekst: str
    periode: Periode | None = None


@dataclass(frozen=True)
class Kengetallen:
    current_ratio: Decimal | None
    current_ratio_reeks: list[tuple[Periode, Decimal | None]]
    laagste_current_ratio: tuple[Periode, Decimal] | None
    solvabiliteit2: Decimal | None
    normatief_ev: Decimal
    publiek_ev: Decimal
    bovenmatig: Decimal               # publiek − normatief (> 0 = boven de signaleringswaarde)
    signalen: list[Signaal]
    parameters: dict[str, Decimal]


def _deel(a: Decimal, b: Decimal) -> Decimal | None:
    return (a / b).quantize(Decimal("0.01")) if b else None


def bereken(balans: Balans, totale_baten: Decimal, liquide_reeks: Iterable[tuple[Periode, Decimal]],
            parameters: dict[str, Decimal] | None = None) -> Kengetallen:
    p = standaard_parameters() | (parameters or {})
    b = balans
    cr = _deel(b.vlottende_activa_excl_liquide + b.liquide_middelen, b.kortlopende_schulden)
    reeks = [(per, _deel(b.vlottende_activa_excl_liquide + liq, b.kortlopende_schulden)) for per, liq in liquide_reeks]
    met = [(per, v) for per, v in reeks if v is not None]
    laagste = min(met, key=lambda x: x[1]) if met else None
    solv = _deel(b.eigen_vermogen + b.voorzieningen, b.totaal_vermogen)
    buffer = max(p["risicobuffer_pct"] * totale_baten, p["risicobuffer_min"])
    normatief = (p["factor_gebouwen"] * b.aanschafwaarde_gebouwen * p["bouwindex"] + b.boekwaarde_overige_mva
                 + buffer).quantize(Decimal("1"))
    publiek = b.eigen_vermogen - p["privaat_vermogen"]

    signalen: list[Signaal] = []
    if cr is not None and cr < p["liquiditeit_signaal"]:
        signalen.append(Signaal("LIQUIDITEIT", f"Liquiditeit {cr} op de balansdatum, onder de signaleringswaarde "
                                               f"{p['liquiditeit_signaal']}"))
    onder = [(per, v) for per, v in met if v < p["liquiditeit_signaal"]]
    if onder:
        signalen.append(Signaal("LIQUIDITEIT_PROGNOSE", f"Geprojecteerde liquiditeit komt onder "
                                                        f"{p['liquiditeit_signaal']} (eerst {onder[0][1]})", onder[0][0]))
    if solv is not None and solv < p["solvabiliteit2_signaal"]:
        signalen.append(Signaal("SOLVABILITEIT", f"Solvabiliteit 2 {solv}, onder de signaleringswaarde "
                                                 f"{p['solvabiliteit2_signaal']}"))
    if publiek > normatief:
        signalen.append(Signaal("BOVENMATIG_EV", f"Publiek eigen vermogen ligt {(publiek - normatief):,.0f} boven het "
                                                 f"normatief eigen vermogen (startpunt voor gesprek, geen norm)"))
    return Kengetallen(cr, reeks, laagste, solv, normatief, publiek, publiek - normatief, signalen, p)


def balans_uit_rekeningen(jaar: int, saldi: Iterable[tuple[str, str, bool, Decimal]]) -> Balans:
    """Balans uit rekeningsaldi (D = +): per rekening (efj-pad als 'code>code>…', type, is_investering, saldo).
    De balanszijde volgt uit de verdichting (1.x activa, 2.x passiva), niet uit het rekeningtype.
    EFJ-indeling: 1.2 MVA (1.2.1 gebouwen), 1.5 vorderingen, 1.4 voorraden, 1.7 liquide middelen,
    2.1 eigen vermogen, 2.2 voorzieningen, 2.4 kortlopende schulden."""
    s = {k: NUL for k in ("vlottend", "liquide", "kort", "ev", "vz", "activa", "gebouwen_aanschaf", "mva", "mva_geb")}
    for pad, typ, is_inv, saldo in saldi:
        codes = pad.split(">") if pad else []
        heeft = lambda c: c in codes  # noqa: E731
        # de EFJ-verdichting bepaalt de balanszijde (een rekening-courant van type ACTIVA kan onder
        # 2.4 kortlopende schulden staan); het rekeningtype is alleen de terugval zonder verdichting
        zijde = "ACTIVA" if codes and codes[0].startswith("1") else "PASSIVA" if codes and codes[0].startswith("2") else typ
        if zijde == "ACTIVA":
            s["activa"] += saldo
            if heeft("1.7"):
                s["liquide"] += saldo
            elif heeft("1.5") or heeft("1.4"):
                s["vlottend"] += saldo
            if heeft("1.2"):
                s["mva"] += saldo
                if heeft("1.2.1"):
                    s["mva_geb"] += saldo
                    if is_inv:
                        s["gebouwen_aanschaf"] += saldo
        elif zijde == "PASSIVA":
            if heeft("2.1"):
                s["ev"] -= saldo
            elif heeft("2.2"):
                s["vz"] -= saldo
            elif heeft("2.4"):
                s["kort"] -= saldo
    return Balans(jaar, s["vlottend"], s["liquide"], s["kort"], s["ev"], s["vz"], s["activa"],
                  s["gebouwen_aanschaf"], s["mva"] - s["mva_geb"])
