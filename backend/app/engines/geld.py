"""Geldrekenen: altijd Decimal, afronden op centen alleen waar het moet (verdelen)."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Sequence

CENT = Decimal("0.01")
NUL = Decimal("0")


def decimaal(x) -> Decimal:
    """Zet een waarde (ook uit JSON: int, str of float) exact om naar Decimal.
    Floats gaan via str() zodat 0.08 ook echt 0.08 wordt."""
    if isinstance(x, Decimal):
        return x
    if isinstance(x, float):
        return Decimal(str(x))
    return Decimal(x)


def rond(x: Decimal) -> Decimal:
    """Afronden op centen, half-up (symmetrisch: -0.005 -> -0.01)."""
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def verdeel(totaal: Decimal, gewichten: Sequence[Decimal | int]) -> list[Decimal]:
    """Verdeel `totaal` naar verhouding van `gewichten`, afgerond op centen. De som van de
    delen is exact `totaal` (afgerond op centen): het afrondingsverschil — de restcent — gaat
    naar de laatste termijn met een gewicht > 0. Termijnen met gewicht 0 krijgen 0."""
    w = [decimaal(g) for g in gewichten]
    if not w:
        raise ValueError("verdeel: geen termijnen")
    if any(g < 0 for g in w):
        raise ValueError("verdeel: negatief gewicht")
    som = sum(w, NUL)
    if som == 0:
        raise ValueError("verdeel: som van de gewichten is 0")
    totaal = rond(decimaal(totaal))
    laatste = max(i for i, g in enumerate(w) if g > 0)
    delen = [rond(totaal * g / som) if i != laatste else NUL for i, g in enumerate(w)]
    delen[laatste] = totaal - sum(delen, NUL)
    return delen
