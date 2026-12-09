"""De meegeleverde systeempatronen (ONTWERP §6) moeten geldig zijn volgens de engine."""
import pytest

from app.engines.typen import Patroon
from app.seed import PATRONEN


@pytest.mark.parametrize("p", PATRONEN, ids=[p["code"] for p in PATRONEN])
def test_systeempatroon_is_geldig(p):
    assert Patroon.uit_dict(p).fouten() == []


def test_codes_uniek():
    codes = [p["code"] for p in PATRONEN]
    assert len(codes) == len(set(codes))
