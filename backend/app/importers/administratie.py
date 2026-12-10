"""Import uit de boekhouding (CSV/Excel, generieke kolommen met aliassen): open posten en
grootboekmutaties. Natuurlijke sleutels zoals de begrotingsimport; `schema` mag leeg zijn
(dan het standaardschema). Puur: de router levert de sleutels en schrijft weg.

Open posten: soort (DEBITEUR/CREDITEUR, ook D/C/deb/cred), relatie_code, relatie_naam,
factuurnummer, factuurdatum, vervaldatum, bedrag_open (positief; negatief = creditnota),
[grootboek, kostenplaats, kostendrager, subsidie, verwachte_betaaldatum].

Grootboek: boekdatum, grootboek, bedrag (debet +) óf debet/credit, [kostenplaats, kostendrager,
subsidie, dagboek, boekstuk, omschrijving, relatie].
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from ..enums import OpenPostSoort
from .begroting import Fout, Sleutels, _tekst, bedrag
from .tabel import Rij, datum, kolom

OPEN_POST_VERPLICHT = {"soort"}
GROOTBOEK_VERPLICHT = {"grootboek"}

SOORTEN = {"debiteur": OpenPostSoort.DEBITEUR, "d": OpenPostSoort.DEBITEUR, "deb": OpenPostSoort.DEBITEUR,
           "debiteuren": OpenPostSoort.DEBITEUR, "crediteur": OpenPostSoort.CREDITEUR, "c": OpenPostSoort.CREDITEUR,
           "cred": OpenPostSoort.CREDITEUR, "crediteuren": OpenPostSoort.CREDITEUR}


@dataclass(frozen=True)
class OpenPostRij:
    regel: int
    soort: OpenPostSoort
    relatie_code: str | None
    relatie_naam: str | None
    factuurnummer: str | None
    factuurdatum: date | None
    vervaldatum: date | None
    bedrag_open: Decimal
    account_id: int | None
    org_unit_id: int | None
    kostendrager_value_id: int | None
    subsidie_value_id: int | None
    verwachte_betaaldatum: date | None


@dataclass(frozen=True)
class GrootboekRij:
    regel: int
    boekdatum: date
    account_id: int
    bedrag: Decimal
    org_unit_id: int | None
    kostendrager_value_id: int | None
    subsidie_value_id: int | None
    dagboek: str | None
    boekstuk: str | None
    omschrijving: str | None
    relatie: str | None


def _sleutels(w: dict, s: Sleutels, standaard_schema: str | None, fout, rekening_verplicht: bool):
    schema_code = _tekst(kolom(w, "schema")) or standaard_schema or ""
    nummer = _tekst(kolom(w, "grootboek", "rekening", "grootboekrekening"))
    account_id = None
    if nummer:
        sid = s.schemas.get(schema_code)
        if sid is None:
            fout("schema", schema_code, f"onbekend rekeningschema '{schema_code}'", "koppelen")
        else:
            account_id = s.rekeningen.get((sid, nummer))
            if account_id is None:
                fout("grootboek", nummer, f"grootboekrekening '{nummer}' bestaat niet in {schema_code}",
                     "aanmaken in het rekeningschema, of koppelen")
    elif rekening_verplicht:
        fout("grootboek", "", "grootboekrekening ontbreekt")
    org = None
    kp = _tekst(kolom(w, "kostenplaats"))
    if kp:
        org = s.kostenplaatsen.get(kp)
        if org is None:
            fout("kostenplaats", kp, f"onbekende kostenplaats '{kp}'", "aanmaken in de org-boom, of koppelen")
    dims = []
    for k, bestaand in (("kostendrager", s.kostendragers), ("subsidie", s.subsidies)):
        code = _tekst(kolom(w, k))
        if code and code not in bestaand:
            fout(k, code, f"onbekende {k} '{code}'", "aanmaken")
        dims.append(bestaand.get(code) if code else None)
    return account_id, org, dims[0], dims[1]


def valideer_open_posten(rijen: list[Rij], s: Sleutels, standaard_schema: str | None
                         ) -> tuple[list[OpenPostRij], list[Fout]]:
    uit, fouten = [], []
    for r in rijen:
        w = r.waarden
        eigen: list[Fout] = []

        def fout(kolom_, waarde, tekst, voorstel="corrigeren"):
            eigen.append(Fout(r.regelnummer, kolom_, str(waarde or ""), tekst, voorstel))

        soort = SOORTEN.get(_tekst(w.get("soort")).lower())
        if soort is None:
            fout("soort", w.get("soort"), "soort moet DEBITEUR of CREDITEUR zijn")
        acc, org, kd, sub = _sleutels(w, s, standaard_schema, fout, rekening_verplicht=False)
        try:
            b = bedrag(kolom(w, "bedrag_open", "openstaand", "bedrag", "saldo"))
        except (InvalidOperation, ValueError):
            b = None
            fout("bedrag_open", kolom(w, "bedrag_open", "bedrag"), "geen geldig bedrag")
        d = {}
        for k, aliassen in (("factuurdatum", ("factuurdatum", "datum")), ("vervaldatum", ("vervaldatum", "vervaldag")),
                            ("verwachte_betaaldatum", ("verwachte_betaaldatum",))):
            try:
                d[k] = datum(kolom(w, *aliassen))
            except ValueError as e:
                fout(k, kolom(w, *aliassen), str(e))
        if eigen:
            fouten += eigen
            continue
        uit.append(OpenPostRij(r.regelnummer, soort, _tekst(kolom(w, "relatie_code", "relatienummer")) or None,
                               _tekst(kolom(w, "relatie_naam", "relatie", "naam")) or None,
                               _tekst(kolom(w, "factuurnummer", "factuur")) or None, d["factuurdatum"],
                               d["vervaldatum"], b, acc, org, kd, sub, d["verwachte_betaaldatum"]))
    return uit, fouten


def valideer_grootboek(rijen: list[Rij], s: Sleutels, standaard_schema: str | None
                       ) -> tuple[list[GrootboekRij], list[Fout]]:
    uit, fouten = [], []
    for r in rijen:
        w = r.waarden
        eigen: list[Fout] = []

        def fout(kolom_, waarde, tekst, voorstel="corrigeren"):
            eigen.append(Fout(r.regelnummer, kolom_, str(waarde or ""), tekst, voorstel))

        acc, org, kd, sub = _sleutels(w, s, standaard_schema, fout, rekening_verplicht=True)
        try:
            bd = datum(kolom(w, "boekdatum", "datum"))
            if bd is None:
                raise ValueError("boekdatum ontbreekt")
        except ValueError as e:
            bd = None
            fout("boekdatum", kolom(w, "boekdatum", "datum"), str(e))
        try:
            if kolom(w, "bedrag") is not None:
                b = bedrag(kolom(w, "bedrag"))
            else:
                deb, cred = kolom(w, "debet"), kolom(w, "credit")
                b = (bedrag(deb) if deb is not None else Decimal(0)) - (bedrag(cred) if cred is not None else Decimal(0))
        except (InvalidOperation, ValueError):
            b = None
            fout("bedrag", kolom(w, "bedrag", "debet", "credit"), "geen geldig bedrag")
        if eigen:
            fouten += eigen
            continue
        uit.append(GrootboekRij(r.regelnummer, bd, acc, b, org, kd, sub,
                                _tekst(kolom(w, "dagboek")) or None, _tekst(kolom(w, "boekstuk", "boekstuknummer")) or None,
                                (_tekst(kolom(w, "omschrijving")) or None), _tekst(kolom(w, "relatie")) or None))
    return uit, fouten
