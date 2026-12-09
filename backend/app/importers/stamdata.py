"""Stamdata-import in hetzelfde Excel-formaat als Futuro (ONTWERP §5.1):

- `Rekeningschema met EFJ coderingen.xlsx`: kolommen Rekeningnummer, Omschrijving, Type rekening,
  Rekeningsoort, BTW toestaan, (Hoofd)verdichting/Subverdichting/Verdichting/Specificatie als
  code+naam-paren (kolom F..M), D/C-boeking code (kolom V).
- `Organisatiestructuur.xlsx`: Bestuur, Sector, Groep, BRIN, Sector2, Kostenplaats
  ("CODE Naam"); kostenplaatsen in rode tekst zijn niet begrootbaar.

De opbouwlogica is overgenomen uit Futuro `backend/app/seed.py` (import_rekeningschema,
import_organisatie), zodat beide applicaties dezelfde boom opleveren.
"""
from __future__ import annotations

import io

import openpyxl
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..enums import (
    DC, AccountSoort, AccountType, Bekostigingssystematiek, GroupLevel, OrgLevel, SchoolType,
)
from ..models import Account, AccountGroup, OrgUnit, Rekeningschema, SystematiekSchema
from .tabel import ImportFout

RED = {"FFFF0000", "FFC00000"}
SECTOR_SCHOOLTYPE = {"BAO EN SBAO": SchoolType.PO, "SO EN VSO": SchoolType.SO, "VO": SchoolType.VO}
TYPES = {"activa": AccountType.ACTIVA, "passiva": AccountType.PASSIVA,
         "kosten": AccountType.KOSTEN, "opbrengsten": AccountType.OPBRENGSTEN}


def _werkblad(data: bytes, *, met_opmaak: bool = False):
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=not met_opmaak)
    except Exception:
        raise ImportFout("Dit is geen leesbaar Excel-bestand (.xlsx)") from None
    return wb.worksheets[0]


# --------------------------------------------------------------------------- #
# Rekeningschema
# --------------------------------------------------------------------------- #
def importeer_rekeningschema(db: Session, org_id: int, data: bytes, *, code: str = "EFJ",
                             naam: str = "Onderwijs (EFJ)", stelsel: str = "EFJ") -> dict:
    if db.execute(select(Rekeningschema).where(Rekeningschema.organization_id == org_id,
                                               Rekeningschema.code == code)).first():
        raise ImportFout(f"Rekeningschema '{code}' bestaat al")
    rows = [list(r) for r in _werkblad(data).iter_rows(values_only=True)]
    kop = next((i for i, r in enumerate(rows) if r and str(r[0] or "").strip().lower() == "rekeningnummer"), None)
    if kop is None:
        raise ImportFout("Kopregel met 'Rekeningnummer' niet gevonden")

    eerste = not db.execute(select(Rekeningschema).where(Rekeningschema.organization_id == org_id)).first()
    schema = Rekeningschema(organization_id=org_id, code=code, naam=naam, stelsel=stelsel, standaard=eerste,
                            personeel_code="4.1" if stelsel == "EFJ" else None,
                            afschrijving_code="4.2" if stelsel == "EFJ" else None)
    db.add(schema)
    db.flush()
    if stelsel == "EFJ" and not db.execute(select(SystematiekSchema).where(
            SystematiekSchema.organization_id == org_id,
            SystematiekSchema.systematiek == Bekostigingssystematiek.ONDERWIJS)).first():
        db.add(SystematiekSchema(organization_id=org_id, systematiek=Bekostigingssystematiek.ONDERWIJS,
                                 schema_id=schema.id))

    groups: dict[tuple[str, str], AccountGroup] = {}
    volgorde = 0

    def groep(level: GroupLevel, gcode, gnaam, parent: AccountGroup | None) -> AccountGroup | None:
        nonlocal volgorde
        if gcode is None or str(gcode).strip() == "" or gnaam is None:
            return parent
        key = (level.value, str(gcode))
        g = groups.get(key)
        if not g:
            volgorde += 1
            g = AccountGroup(organization_id=org_id, schema_id=schema.id, parent_id=parent.id if parent else None,
                             naam=str(gnaam).strip(), code=str(gcode), efj_code=str(gcode), level=level,
                             sort_order=volgorde)
            db.add(g)
            db.flush()
            groups[key] = g
        return g

    def cel(r, c):
        return r[c - 1] if len(r) >= c else None

    n_rek = 0
    nummers: set[str] = set()
    for r in rows[kop + 1:]:
        nummer = cel(r, 1)
        if nummer is None or str(nummer).strip() == "":
            continue
        nummer = str(nummer).strip()
        if nummer in nummers:
            raise ImportFout(f"Rekeningnummer {nummer} komt dubbel voor")
        nummers.add(nummer)
        typ = TYPES.get(str(cel(r, 3) or "").strip().lower())
        if typ is None:
            raise ImportFout(f"Rekening {nummer}: onbekend type '{cel(r, 3)}'")
        hv = groep(GroupLevel.HOOFDVERDICHTING, cel(r, 6), cel(r, 7), None)
        sv = groep(GroupLevel.SUBVERDICHTING, cel(r, 8), cel(r, 9), hv)
        vd = groep(GroupLevel.VERDICHTING, cel(r, 10), cel(r, 11), sv)
        sp = groep(GroupLevel.SPECIFICATIE, cel(r, 12), cel(r, 13), vd)
        diepst = sp or vd or sv or hv
        soort = AccountSoort.INVESTERINGEN if str(cel(r, 4) or "").strip() == "Investeringen" else AccountSoort.OVERIGE
        db.add(Account(organization_id=org_id, schema_id=schema.id, group_id=diepst.id if diepst else None,
                       nummer=nummer, omschrijving=str(cel(r, 2) or "").strip(), type=typ, soort=soort,
                       dc={"D": DC.D, "C": DC.C, "N": DC.N}.get(str(cel(r, 22) or "").strip(), DC.D),
                       btw_toestaan=str(cel(r, 5)).strip() not in ("0", "None", "")))
        n_rek += 1
    db.flush()
    return {"schema_id": schema.id, "verdichtingen": len(groups), "rekeningen": n_rek}


# --------------------------------------------------------------------------- #
# Organisatiestructuur
# --------------------------------------------------------------------------- #
def importeer_organisatie(db: Session, org_id: int, data: bytes) -> dict:
    """Bestuur -> Sector -> Groep -> School (BRIN) -> Kostenplaats."""
    if db.execute(select(OrgUnit).where(OrgUnit.organization_id == org_id)).first():
        raise ImportFout("Er bestaat al een organisatieboom; importeren kan alleen in een lege organisatie")
    ws = _werkblad(data, met_opmaak=True)   # opmaak nodig voor de rode-tekst-detectie
    if str(ws.cell(1, 6).value or "").strip().lower() != "kostenplaats":
        raise ImportFout("Kolom F moet 'Kostenplaats' heten (formaat Organisatiestructuur.xlsx)")

    bestuur = str(ws.cell(2, 1).value or "Bestuur").strip()
    root = OrgUnit(organization_id=org_id, naam=bestuur, level=OrgLevel.BESTUUR, begrootbaar=False,
                   bekostigingssystematiek=Bekostigingssystematiek.ONDERWIJS)
    db.add(root)
    db.flush()

    sector_node = groep_node = school_node = None
    cur_sector = None
    n = {"sectoren": 0, "groepen": 0, "scholen": 0, "kostenplaatsen": 0}
    codes: set[str] = set()
    for r in range(2, ws.max_row + 1):
        sector, groep, brin = ws.cell(r, 2).value, ws.cell(r, 3).value, ws.cell(r, 4).value
        kp_cel = ws.cell(r, 6)
        kp = kp_cel.value
        if sector and str(sector).strip():
            cur_sector = str(sector).strip()
            sector_node = OrgUnit(organization_id=org_id, parent_id=root.id, naam=cur_sector,
                                  level=OrgLevel.SECTOR, begrootbaar=False, sort_order=r)
            db.add(sector_node)
            db.flush()
            groep_node = school_node = None
            n["sectoren"] += 1
        if groep and str(groep).strip():
            groep_node = OrgUnit(organization_id=org_id, parent_id=(sector_node or root).id,
                                 naam=str(groep).strip(), level=OrgLevel.GROEP, begrootbaar=False, sort_order=r)
            db.add(groep_node)
            db.flush()
            school_node = None
            n["groepen"] += 1
        if brin and str(brin).strip() and str(brin).strip().lower() != "nvt":
            b = str(brin).strip()
            school_node = OrgUnit(organization_id=org_id, parent_id=(groep_node or sector_node or root).id,
                                  naam=b, level=OrgLevel.SCHOOL, brin=b, school_type=SECTOR_SCHOOLTYPE.get(cur_sector),
                                  begrootbaar=True, sort_order=r)
            db.add(school_node)
            db.flush()
            n["scholen"] += 1
        if kp and str(kp).strip():
            kleur = kp_cel.font.color if kp_cel.font else None
            rood = bool(kleur and getattr(kleur, "type", None) == "rgb" and str(kleur.rgb).upper() in RED)
            txt = str(kp).strip()
            code, _, naam = txt.partition(" ")
            if code in codes:
                raise ImportFout(f"Kostenplaatscode {code} komt dubbel voor (regel {r})")
            codes.add(code)
            db.add(OrgUnit(organization_id=org_id, parent_id=(school_node or groep_node or sector_node or root).id,
                           naam=naam or txt, code=code, level=OrgLevel.KOSTENPLAATS,
                           school_type=None if rood else SECTOR_SCHOOLTYPE.get(cur_sector),
                           begrootbaar=not rood, sort_order=r))
            n["kostenplaatsen"] += 1
    db.flush()
    return {"root_id": root.id, **n}
