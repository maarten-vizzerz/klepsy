"""Onderwijs-standaardinrichting (ONTWERP §6): patroon- en categorietoewijzingen op
EFJ-verdichtingen. Wordt aangeroepen na het importeren van een EFJ-rekeningschema; idempotent
(bestaande toewijzingen voor het schema blijven staan, er wordt niets dubbel aangemaakt).
Alles is daarna in de UI aan te passen."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .enums import AccountType
from .models import (
    Account, AccountGroup, Kasstroomcategorie, KasstroomcategorieToewijzing, Kasstroompatroon, PatroonToewijzing,
)

# (efj_code, patrooncode, looncomponent)
PATROON_TOEWIJZINGEN = [
    ("3.1", "RIJKSBIJDRAGE_DUO", None),
    ("3.2", "BESCHIKKING_KWARTAAL", None),
    ("3.4", "GELIJK_MAAND", None),
    ("3.5", "GELIJK_MAAND", None),
    ("3.5.5", "OUDERBIJDRAGE", None),
    ("4.1", "OVERIGE_LASTEN_30D", None),        # overige personele lasten; 4.1.1 hieronder specifieker
    ("4.1.1", "BRUTOLOON", None),
    ("4.1.1", "BRUTOLOON", "BRUTO"),
    ("4.1.1", "VAKANTIEGELD", "VAK"),
    ("4.1.1", "EINDEJAARSUITKERING", "EJU"),
    ("4.1.1", "LOONHEFFING_PREMIES", "PENS"),
    ("4.1.1", "LOONHEFFING_PREMIES", "SOC"),
    ("4.1.2.1", "DOTATIE_VOORZIENING", None),
    ("4.2", "AFSCHRIJVINGEN", None),
    ("4.3", "OVERIGE_LASTEN_30D", None),
    ("4.3.4", "ENERGIE_VOORSCHOT", None),
    ("4.3.7", "DOTATIE_VOORZIENING", None),
    ("4.4", "OVERIGE_LASTEN_30D", None),
    ("5", "GELIJK_MAAND", None),
]

CATEGORIE_TOEWIJZINGEN = [
    ("1.2", "INVESTERINGEN"),
    ("1.3", "INVESTERINGEN"),
    ("2.3", "FINANCIERING"),
    ("3.1", "RIJKSBIJDRAGEN"),
    ("3.2", "OVERIGE_OVERHEID"),
    ("3.4", "OVERIGE_BATEN"),
    ("3.5", "OVERIGE_BATEN"),
    ("4.1", "PERSONEEL"),
    ("4.2", "OVERIGE_LASTEN"),
    ("4.3", "HUISVESTING"),
    ("4.4", "OVERIGE_LASTEN"),
    ("5", "INTEREST"),
]


def standaard_toewijzingen(db: Session, org_id: int, schema_id: int) -> dict:
    groepen = {g.efj_code: g.id for g in db.execute(select(AccountGroup).where(
        AccountGroup.organization_id == org_id, AccountGroup.schema_id == schema_id)).scalars() if g.efj_code}
    patronen = {p.code: p.id for p in db.execute(select(Kasstroompatroon).where(
        Kasstroompatroon.organization_id == org_id)).scalars()}
    categorieen = {c.code: c.id for c in db.execute(select(Kasstroomcategorie).where(
        Kasstroomcategorie.organization_id == org_id)).scalars()}

    bestaand = {(t.account_group_id, t.account_id, t.org_unit_id, t.looncomponent_code)
                for t in db.execute(select(PatroonToewijzing).where(PatroonToewijzing.organization_id == org_id,
                                                                    PatroonToewijzing.schema_id == schema_id)).scalars()}
    n_p = n_c = 0
    for code, pcode, lc in PATROON_TOEWIJZINGEN:
        gid, pid = groepen.get(code), patronen.get(pcode)
        if gid and pid and (gid, None, None, lc) not in bestaand:
            db.add(PatroonToewijzing(organization_id=org_id, patroon_id=pid, schema_id=schema_id,
                                     account_group_id=gid, looncomponent_code=lc))
            bestaand.add((gid, None, None, lc))
            n_p += 1
    # dotaties zijn nooit kas, ook als ze buiten 4.1.2.1/4.3.7 staan (bv. 43201 onder 4.3.3)
    if (pid := patronen.get("DOTATIE_VOORZIENING")):
        for a in db.execute(select(Account).where(Account.organization_id == org_id, Account.schema_id == schema_id,
                                                  Account.type == AccountType.KOSTEN)).scalars():
            if a.omschrijving.lower().startswith("dotatie") and (None, a.id, None, None) not in bestaand:
                db.add(PatroonToewijzing(organization_id=org_id, patroon_id=pid, schema_id=schema_id, account_id=a.id))
                n_p += 1

    cat_bestaand = {t.account_group_id for t in db.execute(select(KasstroomcategorieToewijzing).where(
        KasstroomcategorieToewijzing.organization_id == org_id,
        KasstroomcategorieToewijzing.schema_id == schema_id)).scalars()}
    for code, ccode in CATEGORIE_TOEWIJZINGEN:
        gid, cid = groepen.get(code), categorieen.get(ccode)
        if gid and cid and gid not in cat_bestaand:
            db.add(KasstroomcategorieToewijzing(organization_id=org_id, categorie_id=cid, schema_id=schema_id,
                                                account_group_id=gid))
            n_c += 1
    db.flush()
    return {"patroontoewijzingen": n_p, "categorietoewijzingen": n_c}
