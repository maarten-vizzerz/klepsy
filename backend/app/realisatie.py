"""Realisatieservice: bankafschriften wegschrijven (met dedup), matching/classificatie draaien,
en de laag 'vastliggend' (open posten, verplichtingen) als engine-dataclasses laden."""
from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .engines import matching as mt
from .engines.netting import OpenPost
from .engines.verplichtingen import Contract, STANDAARD_CONTRACTPATROON
from .enums import ClassificatieBron, ImportBron, SaldoBron
from .importers.bank import Afschrift
from .importers.tabel import ImportFout
from .models import (
    Account, AccountGroup, Bankrekening, BankMutatie, BankSaldo, Classificatieregel, GrootboekMutatie, ImportBatch,
    Kasstroompatroon, OpenPost as OpenPostORM, Verplichting,
)
from .prognose import groep_paden, patroon_uit_orm


# --------------------------------------------------------------------------- #
# Bankimport
# --------------------------------------------------------------------------- #
def schrijf_afschriften(db: Session, org_id: int, afschriften: list[Afschrift], bestandsnaam: str | None) -> dict:
    """Mutaties en saldi wegschrijven. Onbekende IBAN -> fout (eerst de bankrekening aanmaken).
    Dubbele mutaties (zelfde rekening, boekdatum, bedrag, referentie, omschrijving) worden overgeslagen."""
    banken = {b.iban: b for b in db.execute(select(Bankrekening).where(Bankrekening.organization_id == org_id)).scalars()}
    onbekend = sorted({a.iban for a in afschriften} - set(banken))
    if onbekend:
        raise ImportFout(f"Onbekende bankrekening(en): {', '.join(onbekend)}. Maak ze eerst aan onder Bankrekeningen.")
    batch = ImportBatch(organization_id=org_id, bron=ImportBron.BANK, bestandsnaam=bestandsnaam, status="verwerkt",
                        verwerkt=True, aantal_regels=sum(len(a.regels) for a in afschriften))
    db.add(batch)
    db.flush()
    nieuw_ids: list[int] = []
    dubbel = saldi = 0
    for a in afschriften:
        b = banken[a.iban]
        bestaand = set(db.execute(select(BankMutatie.boekdatum, BankMutatie.bedrag, BankMutatie.referentie,
                                         BankMutatie.omschrijving_hash).where(BankMutatie.bankrekening_id == b.id)).all())
        bestaand = {(d, Decimal(bd), r, h) for d, bd, r, h in bestaand}
        for r in a.regels:
            if r.dedup in bestaand:
                dubbel += 1
                continue
            bestaand.add(r.dedup)
            m = BankMutatie(bankrekening_id=b.id, boekdatum=r.boekdatum, valutadatum=r.valutadatum, bedrag=r.bedrag,
                            tegenrekening_iban=r.tegenrekening_iban, tegenpartij_naam=r.tegenpartij_naam,
                            omschrijving=r.omschrijving, referentie=r.referentie, omschrijving_hash=r.omschrijving_hash,
                            import_batch_id=batch.id, classificatie_bron=ClassificatieBron.ONBEKEND)
            db.add(m)
            db.flush()
            nieuw_ids.append(m.id)
        for d, saldo in a.saldi:
            s = db.execute(select(BankSaldo).where(BankSaldo.bankrekening_id == b.id, BankSaldo.datum == d)).scalar()
            if s is None:
                db.add(BankSaldo(bankrekening_id=b.id, datum=d, saldo=saldo, bron=SaldoBron.IMPORT, import_batch_id=batch.id))
            else:
                s.saldo, s.bron, s.import_batch_id = saldo, SaldoBron.IMPORT, batch.id
            saldi += 1
    db.flush()
    gematcht = matchen(db, org_id, nieuw_ids) if nieuw_ids else {}
    batch.status = f"{len(nieuw_ids)} nieuw, {dubbel} dubbel"
    return {"import_batch_id": batch.id, "nieuw": len(nieuw_ids), "dubbel": dubbel, "saldi": saldi, **gematcht}


# --------------------------------------------------------------------------- #
# Laden van de vastliggende laag
# --------------------------------------------------------------------------- #
def laatste_open_posten_peildatum(db: Session, org_id: int, op_of_voor: date | None = None) -> date | None:
    q = select(func.max(OpenPostORM.peildatum)).where(OpenPostORM.organization_id == org_id)
    if op_of_voor:
        q = q.where(OpenPostORM.peildatum <= op_of_voor)
    return db.execute(q).scalar()


def open_posten(db: Session, org_id: int, op_of_voor: date | None = None, *, betaalde_uitsluiten: bool = True
                ) -> list[OpenPostORM]:
    """De laatste momentopname (op of vóór de datum). Posten waaraan een bankmutatie (t/m de datum)
    is gematcht, zijn betaald en vallen weg — ook als de betaling vóór de momentopname lag
    (de administratie had haar dan nog niet verwerkt)."""
    pd = laatste_open_posten_peildatum(db, org_id, op_of_voor)
    if pd is None:
        return []
    posten = list(db.execute(select(OpenPostORM).where(OpenPostORM.organization_id == org_id,
                                                       OpenPostORM.peildatum == pd)).scalars())
    if betaalde_uitsluiten and posten:
        q = select(BankMutatie.open_post_id).where(BankMutatie.open_post_id.in_([p.id for p in posten]))
        if op_of_voor:
            q = q.where(BankMutatie.boekdatum <= op_of_voor)
        betaald = set(db.execute(q).scalars())
        posten = [p for p in posten if p.id not in betaald]
    return posten


def open_post_dc(p: OpenPostORM) -> OpenPost:
    return OpenPost(p.id, p.soort, Decimal(p.bedrag_open), p.vervaldatum, p.factuurdatum, p.verwachte_betaaldatum,
                    p.account_id, p.org_unit_id, p.kostendrager_value_id, p.subsidie_value_id)


def contracten(db: Session, org_id: int) -> list[tuple[Verplichting, Contract]]:
    accounts = {a.id: a for a in db.execute(select(Account).where(Account.organization_id == org_id)).scalars()}
    patronen = {p.id: patroon_uit_orm(p) for p in db.execute(select(Kasstroompatroon).where(
        Kasstroompatroon.organization_id == org_id)).scalars()}
    uit = []
    for v in db.execute(select(Verplichting).where(Verplichting.organization_id == org_id,
                                                   Verplichting.actief.is_(True))).scalars():
        acc = accounts.get(v.account_id)
        if acc is None:
            continue
        uit.append((v, Contract(v.id, v.account_id, acc.type, Decimal(v.termijnbedrag), v.startdatum, v.einddatum,
                                v.org_unit_id, v.kostendrager_value_id, v.subsidie_value_id,
                                patronen.get(v.patroon_id, STANDAARD_CONTRACTPATROON),
                                Decimal(v.verwacht_jaarbedrag) if v.verwacht_jaarbedrag is not None else None,
                                Decimal(v.indexatie_pct or 0), v.indexatiemaand, v.vervangt_begroting)))
    return uit


def liquide_rekeningen(db: Session, org_id: int) -> set[int]:
    """Rekeningen van bankrekeningen + alles onder EFJ 1.7 (liquide middelen)."""
    ids = set(db.execute(select(Bankrekening.account_id).where(Bankrekening.organization_id == org_id)).scalars())
    groepen = {g.id: g for g in db.execute(select(AccountGroup).where(AccountGroup.organization_id == org_id)).scalars()}
    gpad = groep_paden(db, org_id)
    l17 = {gid for gid, g in groepen.items() if (g.efj_code or "") == "1.7"}
    for a in db.execute(select(Account).where(Account.organization_id == org_id)).scalars():
        if a.group_id and l17 & set(gpad.get(a.group_id, ())):
            ids.add(a.id)
    return ids


# --------------------------------------------------------------------------- #
# Matching
# --------------------------------------------------------------------------- #
def matchen(db: Session, org_id: int, mutatie_ids: list[int] | None = None) -> dict:
    """(Her)classificeer mutaties. Handmatige en in de administratie geboekte classificaties blijven staan."""
    q = (select(BankMutatie).join(Bankrekening).where(Bankrekening.organization_id == org_id,
                                                      BankMutatie.classificatie_bron.not_in(
                                                          [ClassificatieBron.HANDMATIG, ClassificatieBron.ADMINISTRATIE])))
    if mutatie_ids is not None:
        q = q.where(BankMutatie.id.in_(mutatie_ids))
    muts = list(db.execute(q).scalars())
    if not muts:
        return {"geclassificeerd": 0, "onbekend": 0}
    van = min(m.boekdatum for m in muts) - timedelta(days=3)
    tot = max(m.boekdatum for m in muts) + timedelta(days=3)

    # al door andere (bv. handmatige) mutaties gebruikte open posten niet opnieuw matchen
    eigen_ids = {m.id for m in muts}
    bezet = set(db.execute(select(BankMutatie.open_post_id).join(Bankrekening).where(
        Bankrekening.organization_id == org_id, BankMutatie.open_post_id.is_not(None),
        BankMutatie.id.not_in(eigen_ids))).scalars())
    posten = [mt.OpenPostM(p.id, p.soort, Decimal(p.bedrag_open), p.factuurnummer, p.relatie_naam, p.account_id,
                           p.org_unit_id, p.kostendrager_value_id, p.subsidie_value_id)
              for p in open_posten(db, org_id, betaalde_uitsluiten=False) if p.id not in bezet]
    cons = [mt.ContractM(v.id, v.tegenrekening_iban, Decimal(v.termijnbedrag), v.account_id, v.org_unit_id,
                         v.kostendrager_value_id, v.subsidie_value_id) for v, _ in contracten(db, org_id)]
    liquide = liquide_rekeningen(db, org_id)
    gb = [mt.GrootboekM(g.id, g.boekdatum, Decimal(g.bedrag), g.account_id, g.account_id in liquide, g.org_unit_id,
                        g.kostendrager_value_id, g.subsidie_value_id)
          for g in db.execute(select(GrootboekMutatie).where(GrootboekMutatie.organization_id == org_id,
                                                             GrootboekMutatie.boekdatum.between(van, tot))).scalars()]
    regels = [mt.Regel(r.id, r.prioriteit, r.account_id, r.bankrekening_id, r.tegenrekening_iban, r.tegenpartij_bevat,
                       r.omschrijving_regex, r.bedrag_min, r.bedrag_max, r.org_unit_id, r.kostendrager_value_id,
                       r.subsidie_value_id)
              for r in db.execute(select(Classificatieregel).where(Classificatieregel.organization_id == org_id,
                                                                   Classificatieregel.actief.is_(True))).scalars()]
    resultaat = mt.classificeer([mt.Mutatie(m.id, m.bankrekening_id, m.boekdatum, Decimal(m.bedrag), m.tegenrekening_iban,
                                            m.tegenpartij_naam, m.omschrijving, m.referentie) for m in muts],
                                posten, cons, gb, regels)
    per_id = {m.id: m for m in muts}
    tellers = {"geclassificeerd": 0, "onbekend": 0, "open_post": 0, "verplichting": 0, "grootboek": 0, "regel": 0}
    for c in resultaat:
        m = per_id[c.mutatie_id]
        m.classificatie_bron = c.bron
        m.account_id, m.org_unit_id = c.account_id, c.org_unit_id
        m.kostendrager_value_id, m.subsidie_value_id = c.kostendrager_value_id, c.subsidie_value_id
        m.open_post_id, m.verplichting_id, m.classificatieregel_id = c.open_post_id, c.verplichting_id, c.regel_id
        if c.bron == ClassificatieBron.ONBEKEND:
            tellers["onbekend"] += 1
            continue
        tellers["geclassificeerd"] += 1
        tellers["open_post" if c.open_post_id else "verplichting" if c.verplichting_id else
                "grootboek" if c.bron == ClassificatieBron.GROOTBOEK else "regel"] += 1
    db.flush()
    return tellers
