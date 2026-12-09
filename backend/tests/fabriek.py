"""Testfabriek: een klein EFJ-achtig rekeningschema en een org-boom, plus korte constructors.

Verdichtingen (id: pad)                Org-boom
  30 Baten                               1 Bestuur
    31 Rijksbijdragen                      10 School A
  40 Lasten                                  100 Kostenplaats A
    41 Personeelslasten                    20 School B
      411 Lonen en salarissen                200 Kostenplaats B
    42 Afschrijvingen
    43 Huisvesting
    44 Overige lasten
"""
from __future__ import annotations

from decimal import Decimal

from app.enums import AccountType, PatroonSoort
from app.engines.typen import Lijn, Patroon, Toewijzing

D = Decimal
SCHEMA = 1
JAAR = 2027

# nummer: (account_id, type, group_pad)
REKENING = {
    "3110": (5, AccountType.OPBRENGSTEN, (30, 31)),   # rijksbijdrage
    "4110": (1, AccountType.KOSTEN, (40, 41, 411)),   # brutoloon
    "4120": (2, AccountType.KOSTEN, (40, 41, 411)),   # vakantiegeld
    "4130": (3, AccountType.KOSTEN, (40, 41, 411)),   # sociale lasten / loonheffing
    "4210": (7, AccountType.KOSTEN, (40, 42)),        # afschrijvingen
    "4330": (6, AccountType.KOSTEN, (40, 43)),        # energie
    "4410": (4, AccountType.KOSTEN, (40, 44)),        # overige lasten
    "0200": (8, AccountType.ACTIVA, ()),              # balansrekening
}
ACC = {nr: v[0] for nr, v in REKENING.items()}

KP_A = (1, 10, 100)
KP_B = (1, 20, 200)


def maanden(bedrag, jaar: int = JAAR, van: int = 1, tot: int = 12) -> dict:
    return {(jaar, m): D(str(bedrag)) for m in range(van, tot + 1)}


def lijn(id: int, nummer: str, bedragen: dict, org_pad=KP_A, **kw) -> Lijn:
    acc_id, typ, pad = REKENING[nummer]
    return Lijn(id=id, schema_id=SCHEMA, account_id=acc_id, account_type=typ, group_pad=pad,
                org_pad=org_pad, bedragen=bedragen, **kw)


def toewijzing(id: int, patroon_id: int, *, rekening: str | None = None, groep: int | None = None,
               **kw) -> Toewijzing:
    return Toewijzing(id=id, patroon_id=patroon_id, schema_id=kw.pop("schema_id", SCHEMA),
                      account_id=ACC[rekening] if rekening else None, account_group_id=groep, **kw)


def patroon(id: int, soort: PatroonSoort, **kw) -> Patroon:
    return Patroon(id=id, code=kw.pop("code", f"P{id}"), soort=soort, **kw)
