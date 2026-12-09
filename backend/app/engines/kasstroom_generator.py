"""Kasstroomgenerator (ONTWERP §4.2): vertaalt begrote maandbedragen naar kasstromen per patroon.

Werkwijze in drie passen:

1. **Primair** — per begrotingsregel en per jaar worden de maanden gegroepeerd tot *segmenten*
   met dezelfde winnende toewijzing (meestal: het hele jaar). Elk segment wordt volgens zijn
   patroonsoort omgezet naar ruwe kasstromen (excl. btw).
2. **Afgeleid** — regels met een AFGELEID-patroon mét basis (sociale lasten, loonheffing)
   krijgen `basis_pct` × de kasstromen van hun basisregels: zelfde org-eenheid en dimensies,
   rekening = `basis_account_id` of onder `basis_group_id`. Datum = betaalmaand van de
   basisstroom + eigen vertraging. Het eigen begrote bedrag van die regel vervalt dan (anders
   dubbeltelling). Volgorde via topologische sortering; kringen -> melding AFGELEID_CYCLUS.
3. **Btw + uitvoer** — `btw_pct`-opslag op elke stroom; bij `btw_afdracht` een aparte
   AFGELEID-stroom met het omgekeerde btw-bedrag naar/van de Belastingdienst, uiterlijk aan het
   einde van de maand na het aangiftetijdvak.

Teken: het begrote bedrag heeft al het kasstroomteken (Futuro: baten +, lasten −).
Alleen KOSTEN- en OPBRENGSTEN-regels leveren kasstromen op; begrotingsregels op
balansrekeningen worden gemeld en overgeslagen. Investeringen (los aangeleverd) zijn een
uitgave in de aanschafmaand; afschrijvingsrekeningen (`niet_kas_account_ids`) zijn altijd
NIET_KAS, ongeacht toewijzingen.

Semantiek per patroonsoort (segment = maanden van één jaar met dezelfde toewijzing):

    GELIJK_MAAND    elk maandbedrag in zijn eigen maand
    WERKELIJK       som per tijdvak (`frequentie`, default maand), betaald na afloop van het tijdvak
    VAST_TERMIJN    segmenttotaal gelijk verdeeld over de termijnmaanden binnen het segment
    PROFIEL         segmenttotaal naar het maandprofiel (beperkt tot de segmentmaanden)
    EENMALIG        segmenttotaal in betaalmaanden[0]
    VOORSCHOT_MET_AFREKENING
                    voorschotten op de termijnmaanden (`voorschot_termijnbedrag`, of anders
                    totaal / termijnen) + afrekening van het verschil in `afrekenmaand`, of —
                    als `afreken_vertraging_maanden` gezet is — n maanden na december
    AFGELEID        met basis: zie pas 2; zonder basis: eigen maandbedrag (zoals GELIJK_MAAND)
    NIET_KAS        niets

Valt een termijn- of betaalmaand buiten het segment, dan gaat het bedrag naar de laatste maand
van het segment. Op elke betaalperiode wordt daarna `kalender.betaaldatum` toegepast
(vertraging_maanden, betaaldag/maandeinde, vertraging_dagen, eerstvolgende werkdag);
de afrekening krijgt geen extra vertraging_maanden (haar periode is al expliciet).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Iterable, Mapping

from ..enums import AccountType, Frequentie, Herkomst, InvestmentStatus, PatroonSoort
from .geld import NUL, rond, verdeel
from .kalender import Periode, Werkdagfunctie, betaaldatum, is_werkdag, plus_maanden
from .patroon_resolver import PatroonResolver
from .typen import (
    AFGELEID_CYCLUS, AFGELEID_GEEN_BASIS, BALANSREKENING, STANDAARD_PATROON, TIJDVAK_MAANDEN,
    Investering, Kasstroom, Lijn, Melding, Patroon, Toewijzing,
)

KASREKENINGEN = (AccountType.KOSTEN, AccountType.OPBRENGSTEN)


@dataclass(frozen=True)
class Instellingen:
    werkdag: Werkdagfunctie = is_werkdag
    btw_tijdvak: Frequentie = Frequentie.KWARTAAL
    btw_betaaltermijn_maanden: int = 1        # afdracht uiterlijk einde van de maand na het tijdvak
    investering_patroon: Patroon = STANDAARD_PATROON   # aanschafmaand, maandeinde


@dataclass
class Resultaat:
    kasstromen: list[Kasstroom]
    meldingen: list[Melding]

    def totaal(self) -> Decimal:
        return sum((k.bedrag for k in self.kasstromen), NUL)

    def per_maand(self) -> dict[Periode, Decimal]:
        """Som per betaalmaand (op `datum`)."""
        uit: dict[Periode, Decimal] = defaultdict(lambda: NUL)
        for k in self.kasstromen:
            uit[(k.datum.year, k.datum.month)] += k.bedrag
        return dict(sorted(uit.items()))


# --------------------------------------------------------------------------- #
# Interne structuren
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class _Ruw:
    """Kasstroom excl. btw, vóór omzetting naar Kasstroom."""
    datum: date
    bedrag: Decimal
    periode: Periode
    patroon: Patroon
    toewijzing_id: int | None
    herkomst: Herkomst = Herkomst.BEGROTING
    detail: str = ""


@dataclass
class _Segment:
    jaar: int
    patroon: Patroon
    toewijzing_id: int | None
    maanden: list[tuple[int, Decimal]] = field(default_factory=list)   # (maand, bedrag), oplopend

    @property
    def totaal(self) -> Decimal:
        return sum((b for _, b in self.maanden), NUL)

    @property
    def maandset(self) -> set[int]:
        return {m for m, _ in self.maanden}

    @property
    def laatste(self) -> int:
        return self.maanden[-1][0]


class _Meldingen:
    """Verzamelt meldingen; één per (code, regel, toewijzingen) — de vroegste periode blijft."""

    def __init__(self):
        self._m: dict[tuple, Melding] = {}

    def add(self, m: Melding | None):
        if m is not None:
            self._m.setdefault((m.code, m.lijn_id, m.toewijzing_ids), m)

    def lijst(self) -> list[Melding]:
        return list(self._m.values())


def _datum(periode: Periode, p: Patroon, inst: Instellingen, *, maandvertraging: bool = True) -> date:
    return betaaldatum(periode, betaaldag=p.betaaldag,
                       vertraging_maanden=p.vertraging_maanden if maandvertraging else 0,
                       vertraging_dagen=p.vertraging_dagen, werkdag=inst.werkdag)


# --------------------------------------------------------------------------- #
# Pas 1 — primaire kasstromen per segment
# --------------------------------------------------------------------------- #
def _termijnen(seg: _Segment) -> list[int]:
    t = [m for m in seg.patroon.termijnmaanden() if m in seg.maandset]
    return t or [seg.laatste]


def _primair(seg: _Segment, lijn: Lijn, inst: Instellingen) -> list[_Ruw]:
    p, j = seg.patroon, seg.jaar

    def ruw(maand: int, bedrag: Decimal, detail: str = "", *, periode: Periode | None = None,
            maandvertraging: bool = True) -> _Ruw:
        per = periode or (j, maand)
        return _Ruw(_datum(per, p, inst, maandvertraging=maandvertraging), bedrag, (j, maand), p,
                    seg.toewijzing_id, detail=detail)

    soort = p.soort
    if soort == PatroonSoort.NIET_KAS:
        return []
    if soort in (PatroonSoort.GELIJK_MAAND, PatroonSoort.AFGELEID):   # AFGELEID hier: zonder basis
        return [ruw(m, rond(b)) for m, b in seg.maanden]
    if soort == PatroonSoort.WERKELIJK:
        n = TIJDVAK_MAANDEN[p.frequentie or Frequentie.MAAND]
        tijdvakken: dict[int, Decimal] = defaultdict(lambda: NUL)
        for m, b in seg.maanden:
            tijdvakken[((m - 1) // n + 1) * n] += b          # sleutel = laatste maand van het tijdvak
        return [ruw(einde, rond(b), "tijdvak") for einde, b in sorted(tijdvakken.items())]
    if soort == PatroonSoort.VAST_TERMIJN:
        t = _termijnen(seg)
        return [ruw(m, b, "termijn") for m, b in zip(t, verdeel(seg.totaal, [1] * len(t)))]
    if soort == PatroonSoort.PROFIEL:
        assert p.maandprofiel is not None
        ms = [m for m, _ in seg.maanden]
        gewichten = [p.maandprofiel[m - 1] for m in ms]
        if sum(gewichten, NUL) == 0:
            return [ruw(seg.laatste, rond(seg.totaal), "profiel")]
        return [ruw(m, b, "profiel") for m, b in zip(ms, verdeel(seg.totaal, gewichten))]
    if soort == PatroonSoort.EENMALIG:
        assert p.betaalmaanden
        m0 = p.betaalmaanden[0]
        return [ruw(m0 if m0 in seg.maandset else seg.laatste, rond(seg.totaal), "eenmalig")]
    if soort == PatroonSoort.VOORSCHOT_MET_AFREKENING:
        t = _termijnen(seg)
        totaal = rond(seg.totaal)
        if p.voorschot_termijnbedrag is None:
            voorschotten = verdeel(totaal, [1] * len(t))
        else:
            teken = Decimal(-1) if lijn.account_type == AccountType.KOSTEN else Decimal(1)
            voorschotten = [teken * rond(p.voorschot_termijnbedrag)] * len(t)
        uit = [ruw(m, b, "voorschot") for m, b in zip(t, voorschotten)]
        afrekening = totaal - sum(voorschotten, NUL)
        if afrekening:
            if p.afreken_vertraging_maanden is not None:
                per = plus_maanden((j, 12), p.afreken_vertraging_maanden)
            else:
                per = (j, p.afrekenmaand or 12)
            uit.append(ruw(seg.laatste, afrekening, "afrekening", periode=per, maandvertraging=False))
        return uit
    raise AssertionError(f"onbekende patroonsoort {soort}")


def _segmenten(lijn: Lijn, resolver: PatroonResolver, meldingen: _Meldingen) -> list[_Segment]:
    """Groepeer de maandbedragen per (jaar, winnende toewijzing). Perioden waarin een
    AFGELEID-patroon mét basis geldt worden overgeslagen (die rekent pas 2)."""
    segs: dict[tuple[int, int | None], _Segment] = {}
    for periode in sorted(lijn.bedragen):
        res = resolver.resolveer(lijn, periode)
        meldingen.add(res.melding)
        if res.patroon.heeft_basis:
            continue
        sleutel = (periode[0], res.toewijzing_id)
        seg = segs.setdefault(sleutel, _Segment(periode[0], res.patroon, res.toewijzing_id))
        seg.maanden.append((periode[1], lijn.bedragen[periode]))
    return [s for s in segs.values() if s.maanden]


# --------------------------------------------------------------------------- #
# Pas 2 — afgeleide kasstromen
# --------------------------------------------------------------------------- #
def _past_op_basis(p: Patroon, basis: Lijn) -> bool:
    return (p.basis_account_id is not None and p.basis_account_id == basis.account_id) or (
        p.basis_group_id is not None and p.basis_group_id in basis.group_pad)


def _afgeleid(lijnen: list[Lijn], resolver: PatroonResolver, ruw: dict[int, list[_Ruw]],
              inst: Instellingen, meldingen: _Meldingen) -> None:
    # Basispatronen die een regel (in enige periode) kan krijgen
    basispatronen: dict[int, list[Patroon]] = {}
    for lijn in lijnen:
        ps = []
        for k in resolver.kandidaten(lijn):
            p = resolver.effectief_patroon(k.toewijzing)
            if isinstance(p, Patroon) and p.heeft_basis:
                ps.append(p)
        if ps:
            basispatronen[lijn.id] = ps
    if not basispatronen:
        return

    per_sleutel: dict[tuple, list[Lijn]] = defaultdict(list)
    for lijn in lijnen:
        per_sleutel[lijn.dimensiesleutel].append(lijn)
    op_id = {lijn.id: lijn for lijn in lijnen}
    afh: dict[int, list[Lijn]] = {
        lid: [b for b in per_sleutel[op_id[lid].dimensiesleutel]
              if b.id != lid and any(_past_op_basis(p, b) for p in ps)]
        for lid, ps in basispatronen.items()
    }

    # Topologische volgorde (DFS); kringen worden gemeld en niet doorgerekend
    volgorde: list[int] = []
    status: dict[int, str] = {}
    in_kring: set[int] = set()

    def bezoek(lid: int, pad: list[int]):
        if status.get(lid) == "klaar":
            return
        if status.get(lid) == "bezig":
            kring = pad[pad.index(lid):]
            in_kring.update(kring)
            return
        status[lid] = "bezig"
        for b in afh.get(lid, []):
            if b.id in basispatronen:
                bezoek(b.id, pad + [b.id])
        status[lid] = "klaar"
        volgorde.append(lid)

    for lid in sorted(basispatronen):
        bezoek(lid, [lid])
    for lid in sorted(in_kring):
        meldingen.add(Melding(AFGELEID_CYCLUS, f"regel {lid}: AFGELEID-patroon verwijst (indirect) naar "
                                               f"zichzelf; geen afgeleide kasstroom berekend", lid))

    for lid in volgorde:
        if lid in in_kring:
            continue
        lijn = op_id[lid]
        gebruikt = False
        for basis in afh[lid]:
            for f in ruw.get(basis.id, []):
                res = resolver.resolveer(lijn, f.periode)
                p = res.patroon
                if not (p.heeft_basis and _past_op_basis(p, basis)):
                    continue
                bedrag = rond(f.bedrag * p.basis_pct)
                if not bedrag:
                    continue
                gebruikt = True
                ruw.setdefault(lid, []).append(_Ruw(
                    _datum((f.datum.year, f.datum.month), p, inst), bedrag, f.periode, p, res.toewijzing_id,
                    Herkomst.AFGELEID, f"{p.basis_pct} × regel {basis.id}"))
        if not gebruikt and any(lijn.bedragen.get(per) and resolver.resolveer(lijn, per).patroon.heeft_basis
                                for per in lijn.bedragen):
            meldingen.add(Melding(AFGELEID_GEEN_BASIS, f"regel {lid}: AFGELEID-patroon vindt geen basisregels "
                                                       f"bij dezelfde eenheid/dimensies; begroot bedrag vervalt", lid))


# --------------------------------------------------------------------------- #
# Pas 3 — btw en uitvoer
# --------------------------------------------------------------------------- #
def _uitvoer(lijn: Lijn, r: _Ruw, inst: Instellingen) -> list[Kasstroom]:
    p = r.patroon

    def ks(datum: date, bedrag: Decimal, herkomst: Herkomst, detail: str) -> Kasstroom:
        return Kasstroom(datum, bedrag, herkomst, lijn.id, lijn.account_id, lijn.org_unit_id,
                         lijn.kostendrager_value_id, lijn.subsidie_value_id, r.periode, p.id,
                         r.toewijzing_id, detail)

    btw = rond(r.bedrag * p.btw_pct) if p.btw_pct else NUL
    uit = [ks(r.datum, r.bedrag + btw, r.herkomst, r.detail)]
    if btw and p.btw_afdracht:
        n = TIJDVAK_MAANDEN[inst.btw_tijdvak]
        einde = (r.periode[0], ((r.periode[1] - 1) // n + 1) * n)
        datum = betaaldatum(einde, vertraging_maanden=inst.btw_betaaltermijn_maanden, werkdag=inst.werkdag)
        uit.append(ks(datum, -btw, Herkomst.AFGELEID, "btw-afdracht" if btw > 0 else "btw-teruggave"))
    return uit


# --------------------------------------------------------------------------- #
# Publieke functie
# --------------------------------------------------------------------------- #
def genereer(lijnen: Iterable[Lijn], toewijzingen: Iterable[Toewijzing], patronen: Mapping[int, Patroon],
             investeringen: Iterable[Investering] = (), niet_kas_account_ids: Iterable[int] = (),
             instellingen: Instellingen | None = None) -> Resultaat:
    inst = instellingen or Instellingen()
    niet_kas = set(niet_kas_account_ids)
    resolver = PatroonResolver(toewijzingen, patronen)
    meldingen = _Meldingen()

    kaslijnen: list[Lijn] = []
    for lijn in lijnen:
        if lijn.account_type not in KASREKENINGEN:
            if any(lijn.bedragen.values()):
                meldingen.add(Melding(BALANSREKENING, f"regel {lijn.id} staat op een balansrekening "
                                                      f"({lijn.account_type.value}); geen kasstroom afgeleid",
                                      lijn.id))
            continue
        if lijn.account_id in niet_kas:
            continue
        kaslijnen.append(lijn)

    ruw: dict[int, list[_Ruw]] = {}
    for lijn in kaslijnen:
        for seg in _segmenten(lijn, resolver, meldingen):
            stromen = [r for r in _primair(seg, lijn, inst) if r.bedrag]
            if stromen:
                ruw.setdefault(lijn.id, []).extend(stromen)

    _afgeleid(kaslijnen, resolver, ruw, inst, meldingen)

    op_id = {lijn.id: lijn for lijn in kaslijnen}
    kasstromen = [k for lid, rs in ruw.items() for r in rs for k in _uitvoer(op_id[lid], r, inst)]

    ip = inst.investering_patroon
    for inv in investeringen:
        if inv.status == InvestmentStatus.AFGEKEURD or not inv.bedrag:
            continue
        kasstromen.append(Kasstroom(_datum(inv.aanschaf, ip, inst), -rond(inv.bedrag), Herkomst.INVESTERING,
                                    inv.id, inv.account_id, inv.org_unit_id, periode=inv.aanschaf,
                                    patroon_id=ip.id, detail="aanschaf"))

    kasstromen.sort(key=lambda k: (k.datum, k.herkomst.value, k.herkomst_id or 0, k.detail))
    return Resultaat(kasstromen, meldingen.lijst())
