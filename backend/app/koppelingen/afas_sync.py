"""AFAS-synchronisatie: grootboekmutaties, bank (uit de bankdagboeken), banksaldi, beginbalans
en open posten in één transactie ophalen en wegschrijven.

Semantiek per stroom:
- Grootboekmutaties: venster vanaf `vanaf` wordt vervangen (eerdere AFAS-regels in dat venster
  eruit). Regels uit bankdagboeken en beginbalansregels gaan niet in `grootboek_mutatie` (die
  zitten in de bankmutaties resp. `balance_entry`).
- Bankmutaties: upsert op `referentie` (stabiele AFAS-sleutel). Handmatige classificaties blijven
  staan; verdwenen AFAS-regels in het venster worden verwijderd (handmatig geclassificeerde
  blijven en worden gemeld).
- Banksaldo: afgeleid uit beginbalans + mutaties (zie importers.afas.banksaldi).
- Beginbalans (periode 0) vervangt de beginbalans van dat jaar (kengetallen), als ingesteld.
- Open posten: momentopname met peildatum = vandaag (vervangt dezelfde peildatum).

CLI (voor cron): `python -m app.koppelingen.afas_sync` synchroniseert alle actieve AFAS-koppelingen.
"""
from __future__ import annotations

import copy
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .. import audit, realisatie
from ..enums import ClassificatieBron, ImportBron, KoppelingSoort, OpenPostSoort, SaldoBron
from ..importers import administratie as adm
from ..importers import afas as af
from ..models import (
    Account, BalanceEntry, Bankrekening, BankMutatie, BankSaldo, GrootboekMutatie, ImportBatch, Koppeling, OpenPost,
    Rekeningschema, User,
)
from .afas_client import AfasClient, AfasFout, Filter
from .geheim import GeheimFout, ontsleutel

STANDAARD_INSTELLINGEN: dict[str, Any] = {
    "vanaf": None,                     # ISO-datum; leeg = 1 januari van het lopende jaar
    "grootboek": {
        "connector": "Klepsy_Grootboekmutaties",
        "velden": {"boekjaar": "Boekjaar", "periode": "Periode", "dagboek": "Dagboek", "boekstuk": "Boekstuknummer",
                   "regel": "Volgnummer", "boekdatum": "Boekdatum", "grootboek": "Rekeningnummer",
                   "debet": "Bedrag_debet", "credit": "Bedrag_credit", "omschrijving": "Omschrijving",
                   "kostenplaats": "Kostenplaats", "kostendrager": "Kostendrager", "relatie": "Naam_relatie",
                   "factuurnummer": "Factuurnummer"},
    },
    "open_posten": [
        {"connector": "Klepsy_OpenPostenDebiteuren", "soort": "DEBITEUR", "teken_omkeren": False,
         "velden": {"relatie_code": "Debiteurnummer", "relatie_naam": "Naam", "factuurnummer": "Factuurnummer",
                    "factuurdatum": "Factuurdatum", "vervaldatum": "Vervaldatum", "bedrag_open": "Openstaand"}},
        {"connector": "Klepsy_OpenPostenCrediteuren", "soort": "CREDITEUR", "teken_omkeren": False,
         "velden": {"relatie_code": "Crediteurnummer", "relatie_naam": "Naam", "factuurnummer": "Factuurnummer",
                    "factuurdatum": "Factuurdatum", "vervaldatum": "Vervaldatum", "bedrag_open": "Openstaand"}},
    ],
    "bankdagboeken": {},               # {"<dagboekcode>": "<IBAN van de bankrekening in Klepsy>"}
    "doorgeefrekeningen": [],          # rekeningnummers: te rubriceren, kruisposten, debiteuren, crediteuren
    "beginbalans_overnemen": True,
}


def instellingen(k: Koppeling) -> dict[str, Any]:
    """Opgeslagen instellingen over de standaard heen (per sleutel)."""
    uit = copy.deepcopy(STANDAARD_INSTELLINGEN)
    for sleutel, waarde in (k.instellingen or {}).items():
        if sleutel in uit:
            uit[sleutel] = waarde
    return uit


def client_voor(k: Koppeling, **kw) -> AfasClient:
    if not k.token_versleuteld:
        raise AfasFout("Er is geen AFAS-token ingesteld.")
    try:
        token = ontsleutel(k.token_versleuteld)
    except GeheimFout as e:
        raise AfasFout(str(e)) from None
    from ..config import settings
    kw.setdefault("timeout", settings.koppeling_timeout)
    return AfasClient(k.omgeving_id, k.omgevingstype, token, **kw)


def _vanaf(inst: dict, vandaag: date) -> date:
    return date.fromisoformat(inst["vanaf"]) if inst.get("vanaf") else date(vandaag.year, 1, 1)


def _standaard_schema(db: Session, org_id: int) -> str | None:
    s = db.execute(select(Rekeningschema).where(Rekeningschema.organization_id == org_id)
                   .order_by(Rekeningschema.standaard.desc(), Rekeningschema.id)).scalars().first()
    return s.code if s else None


def _rekeningnummers(db: Session, org_id: int, nummers: list[str]) -> tuple[set[int], list[str]]:
    rows = db.execute(select(Account.id, Account.nummer).where(Account.organization_id == org_id,
                                                               Account.nummer.in_(nummers or ["\0"]))).all()
    gevonden = {n for _, n in rows}
    return {i for i, _ in rows}, [n for n in nummers if n not in gevonden]


# --------------------------------------------------------------------------- #
# Toets: verbinding, connectors en velden
# --------------------------------------------------------------------------- #
def toets(k: Koppeling, client: AfasClient) -> dict:
    inst = instellingen(k)
    meta = client.metainfo()
    beschikbaar = {c.get("id") for c in meta.get("getConnectors") or []}
    stromen = [("grootboek", inst["grootboek"], af.GROOTBOEK_VELDEN)] + [
        (f"open_posten:{o.get('soort')}", o, af.OPEN_POST_VELDEN) for o in inst["open_posten"]]
    uit = {"verbonden": True, "getconnectors": sorted(c for c in beschikbaar if c), "stromen": []}
    for naam, cfg, spec in stromen:
        conn = cfg.get("connector")
        s: dict[str, Any] = {"stroom": naam, "connector": conn, "aanwezig": conn in beschikbaar}
        if s["aanwezig"]:
            velden = client.velden(conn)
            s["velden"] = [{"id": v.get("id"), "label": v.get("label"), "type": v.get("dataType")} for v in velden]
            s["problemen"] = af.ontbrekend(spec, cfg.get("velden") or {}, velden)
            s["voorstel"] = af.stel_voor(spec, velden)
        else:
            s["problemen"] = [f"GetConnector '{conn}' is niet beschikbaar voor dit token"]
        uit["stromen"].append(s)
    return uit


# --------------------------------------------------------------------------- #
# Synchronisatie
# --------------------------------------------------------------------------- #
def synchroniseer(db: Session, k: Koppeling, client: AfasClient, user: User | None = None,
                  vandaag: date | None = None) -> dict:
    """Alles in de transactie van `db`; de aanroeper commit (of rolt terug bij AfasFout)."""
    from ..routers.begrotingen import _sleutels   # natuurlijke sleutels (rekening, kostenplaats, dimensies)

    vandaag = vandaag or date.today()
    org_id = k.organization_id
    inst = instellingen(k)
    vanaf = _vanaf(inst, vandaag)
    sleutels, _ = _sleutels(db, org_id)
    schema = _standaard_schema(db, org_id)
    status: dict[str, Any] = {"vanaf": vanaf.isoformat(), "meldingen": []}

    batch = ImportBatch(organization_id=org_id, bron=ImportBron.AFAS, bestandsnaam=f"AFAS {k.omgeving_id}",
                        status="bezig", verwerkt=True, aantal_regels=0)
    db.add(batch)
    db.flush()

    # ---- grootboek ------------------------------------------------------- #
    gb = inst["grootboek"]
    velden = gb.get("velden") or {}
    problemen = af.ontbrekend(af.GROOTBOEK_VELDEN, velden)
    if problemen:
        raise AfasFout("Veldtoewijzing grootboek onvolledig: " + "; ".join(problemen))
    filters = [Filter(velden["boekdatum"], ">=", f"{vanaf.isoformat()}T00:00:00")]
    rijen = af.naar_rijen(client.rijen(gb["connector"], filters), velden)
    regels, fouten = adm.valideer_grootboek(rijen, sleutels, schema)
    extra = af.extra_per_regel(rijen)
    batch.aantal_regels += len(rijen)
    status["grootboek"] = {"opgehaald": len(rijen), "fouten": len(fouten),
                           "voorbeeldfouten": [f.__dict__ for f in fouten[:20]]}

    # bankdagboeken -> bankrekening
    banken = {b.iban: b for b in db.execute(select(Bankrekening).where(Bankrekening.organization_id == org_id)).scalars()}
    dagboek_bank: dict[str, Bankrekening] = {}
    for dagboek, iban in (inst["bankdagboeken"] or {}).items():
        b = banken.get((iban or "").replace(" ", "").upper())
        if b is None:
            status["meldingen"].append(f"bankdagboek {dagboek}: bankrekening {iban} bestaat niet in Klepsy")
        else:
            dagboek_bank[str(dagboek)] = b
    if not dagboek_bank:
        status["meldingen"].append("geen bankdagboeken ingesteld: er worden geen bankmutaties overgenomen")

    # grootboekmutaties (venster vervangen)
    afas_batches = select(ImportBatch.id).where(ImportBatch.organization_id == org_id, ImportBatch.bron == ImportBron.AFAS)
    db.execute(delete(GrootboekMutatie).where(GrootboekMutatie.organization_id == org_id,
                                              GrootboekMutatie.boekdatum >= vanaf,
                                              GrootboekMutatie.import_batch_id.in_(afas_batches)))
    gb_regels = [r for r in regels if r.dagboek not in dagboek_bank and not af.is_beginbalans(extra[r.regel])]
    if gb_regels:
        db.execute(GrootboekMutatie.__table__.insert(), [dict(
            organization_id=org_id, boekdatum=r.boekdatum, account_id=r.account_id, org_unit_id=r.org_unit_id,
            kostendrager_value_id=r.kostendrager_value_id, subsidie_value_id=r.subsidie_value_id, bedrag=r.bedrag,
            dagboek=r.dagboek, boekstuk=r.boekstuk, omschrijving=(r.omschrijving or "")[:300] or None,
            relatie=(r.relatie or "")[:120] or None, import_batch_id=batch.id) for r in gb_regels])
    status["grootboek"]["weggeschreven"] = len(gb_regels)

    # ---- bank ------------------------------------------------------------ #
    doorgeef, onbekend = _rekeningnummers(db, org_id, [str(n) for n in inst["doorgeefrekeningen"] or []])
    if onbekend:
        status["meldingen"].append(f"doorgeefrekening(en) onbekend in het rekeningschema: {', '.join(onbekend)}")
    liquide = realisatie.liquide_rekeningen(db, org_id)
    bregels, tellers = af.bankregels(regels, extra, {d: b.account_id for d, b in dagboek_bank.items()}, doorgeef, liquide)
    status["bank"] = {**_schrijf_bank(db, org_id, bregels, dagboek_bank, vanaf, batch.id), **tellers}

    saldi, meldingen = af.banksaldi(regels, extra, {b.account_id for b in dagboek_bank.values()}, vanaf)
    status["meldingen"] += meldingen
    per_account = {b.account_id: b for b in dagboek_bank.values()}
    for acc, (datum, saldo) in saldi.items():
        b = per_account[acc]
        s = db.execute(select(BankSaldo).where(BankSaldo.bankrekening_id == b.id, BankSaldo.datum == datum)).scalar()
        if s is None:
            db.add(BankSaldo(bankrekening_id=b.id, datum=datum, saldo=saldo, bron=SaldoBron.IMPORT, import_batch_id=batch.id))
        elif s.bron != SaldoBron.HANDMATIG:
            s.saldo, s.bron, s.import_batch_id = saldo, SaldoBron.IMPORT, batch.id
    status["bank"]["saldi"] = {per_account[a].iban: {"datum": d.isoformat(), "saldo": f"{s:.2f}"} for a, (d, s) in saldi.items()}

    # ---- beginbalans ----------------------------------------------------- #
    if inst.get("beginbalans_overnemen"):
        bb = af.beginbalans(regels, extra)
        for jaar, posten in bb.items():
            db.execute(delete(BalanceEntry).where(BalanceEntry.organization_id == org_id, BalanceEntry.jaar == jaar,
                                                  BalanceEntry.is_beginbalans.is_(True)))
            for (acc, org), bedrag in posten.items():
                if bedrag:
                    db.add(BalanceEntry(organization_id=org_id, account_id=acc, org_unit_id=org, jaar=jaar, maand=1,
                                        bedrag=bedrag, is_beginbalans=True, toelichting="AFAS beginbalans"))
            som = sum(posten.values(), Decimal(0))
            if som:
                status["meldingen"].append(f"beginbalans {jaar} sluit niet (verschil {som}); "
                                           "controleer of alle rekeningen in het rekeningschema staan")
        status["beginbalans"] = sorted(bb)

    # ---- open posten ----------------------------------------------------- #
    status["open_posten"] = []
    oud = select(OpenPost.id).where(OpenPost.organization_id == org_id, OpenPost.peildatum == vandaag)
    db.execute(BankMutatie.__table__.update().where(BankMutatie.open_post_id.in_(oud)).values(open_post_id=None))
    db.execute(delete(OpenPost).where(OpenPost.organization_id == org_id, OpenPost.peildatum == vandaag))
    for cfg in inst["open_posten"] or []:
        if not cfg.get("connector"):
            continue
        v = cfg.get("velden") or {}
        problemen = af.ontbrekend(af.OPEN_POST_VELDEN, v)
        if problemen:
            raise AfasFout(f"Veldtoewijzing {cfg['connector']} onvolledig: " + "; ".join(problemen))
        soort = OpenPostSoort(cfg.get("soort", "DEBITEUR"))
        rijen = af.naar_rijen(client.rijen(cfg["connector"]), v, {"soort": soort.value})
        posten, fouten = adm.valideer_open_posten(rijen, sleutels, schema)
        batch.aantal_regels += len(rijen)
        for p in posten:
            bedrag = -p.bedrag_open if cfg.get("teken_omkeren") else p.bedrag_open
            if not bedrag:
                continue
            db.add(OpenPost(organization_id=org_id, soort=p.soort, relatie_code=p.relatie_code,
                            relatie_naam=p.relatie_naam, factuurnummer=p.factuurnummer, factuurdatum=p.factuurdatum,
                            vervaldatum=p.vervaldatum, bedrag_open=bedrag, account_id=p.account_id,
                            org_unit_id=p.org_unit_id, kostendrager_value_id=p.kostendrager_value_id,
                            subsidie_value_id=p.subsidie_value_id, peildatum=vandaag, import_batch_id=batch.id))
        status["open_posten"].append({"connector": cfg["connector"], "soort": soort.value, "posten": len(posten),
                                      "fouten": len(fouten), "voorbeeldfouten": [f.__dict__ for f in fouten[:20]]})
    db.flush()

    # ---- matching voor wat niet in de administratie geclassificeerd is ----- #
    status["matching"] = realisatie.matchen(db, org_id)

    batch.status = (f"grootboek {status['grootboek']['weggeschreven']}, bank {status['bank']['nieuw']} nieuw / "
                    f"{status['bank']['bijgewerkt']} bijgewerkt")[:200]
    status["import_batch_id"] = batch.id
    k.laatste_sync_op = datetime.now(timezone.utc)
    k.laatste_sync_status = {"ok": True, **status}
    audit.log(db, user, "koppeling.sync", "koppeling", k.id,
              {"import_batch_id": batch.id, "grootboek": status["grootboek"]["weggeschreven"],
               "bank_nieuw": status["bank"]["nieuw"], "meldingen": len(status["meldingen"])}, organization_id=org_id)
    return status


def _schrijf_bank(db: Session, org_id: int, bregels: list[af.BankRegel], dagboek_bank: dict[str, Bankrekening],
                  vanaf: date, batch_id: int) -> dict:
    ids = [b.id for b in dagboek_bank.values()]
    bestaand = {(m.bankrekening_id, m.referentie): m for m in db.execute(select(BankMutatie).where(
        BankMutatie.bankrekening_id.in_(ids or [0]), BankMutatie.referentie.like("afas:%"))).scalars()}
    tel = {"nieuw": 0, "bijgewerkt": 0, "verwijderd": 0, "handmatig_behouden": 0}
    gezien = set()
    for r in bregels:
        bank = dagboek_bank[r.dagboek]
        sleutel = (bank.id, r.sleutel)
        gezien.add(sleutel)
        bron = ClassificatieBron.ADMINISTRATIE if r.account_id else ClassificatieBron.ONBEKEND
        velden = dict(boekdatum=r.boekdatum, bedrag=r.bedrag, tegenrekening_iban=r.tegenrekening_iban,
                      tegenpartij_naam=(r.tegenpartij_naam or "")[:200] or None, omschrijving=r.omschrijving)
        klas = dict(account_id=r.account_id, org_unit_id=r.org_unit_id, kostendrager_value_id=r.kostendrager_value_id,
                    subsidie_value_id=r.subsidie_value_id, classificatie_bron=bron)
        m = bestaand.get(sleutel)
        if m is None:
            db.add(BankMutatie(bankrekening_id=bank.id, referentie=r.sleutel, import_batch_id=batch_id,
                               omschrijving_hash="", **velden, **klas))
            tel["nieuw"] += 1
            continue
        for k_, v in velden.items():
            setattr(m, k_, v)
        if m.classificatie_bron != ClassificatieBron.HANDMATIG and (
                bron == ClassificatieBron.ADMINISTRATIE or m.classificatie_bron == ClassificatieBron.ADMINISTRATIE):
            # in AFAS (her)geboekt, of uit een doorgeefrekening gehaald: administratie is leidend
            for k_, v in klas.items():
                setattr(m, k_, v)
            m.open_post_id = m.verplichting_id = m.classificatieregel_id = None
        tel["bijgewerkt"] += 1
    for sleutel, m in bestaand.items():
        if sleutel in gezien or m.boekdatum < vanaf:
            continue
        if m.classificatie_bron == ClassificatieBron.HANDMATIG:
            tel["handmatig_behouden"] += 1
        else:
            db.delete(m)
            tel["verwijderd"] += 1
    db.flush()
    return tel


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def main() -> int:
    from ..database import SessionLocal
    fout = 0
    with SessionLocal() as db:
        for k in db.execute(select(Koppeling).where(Koppeling.soort == KoppelingSoort.AFAS,
                                                    Koppeling.actief.is_(True))).scalars().all():
            try:
                with client_voor(k) as c:
                    s = synchroniseer(db, k, c)
                db.commit()
                print(f"koppeling {k.id} ({k.naam}): {s['grootboek']['weggeschreven']} grootboekregels, "
                      f"bank {s['bank']['nieuw']} nieuw")
            except AfasFout as e:
                db.rollback()
                registreer_fout(db, k, str(e))
                db.commit()
                print(f"koppeling {k.id} ({k.naam}): FOUT {e}")
                fout = 1
    return fout


def registreer_fout(db: Session, k: Koppeling, tekst: str) -> None:
    k.laatste_sync_op = datetime.now(timezone.utc)
    k.laatste_sync_status = {"ok": False, "fout": tekst}
    audit.log(db, None, "koppeling.sync_fout", "koppeling", k.id, {"fout": tekst}, organization_id=k.organization_id)


if __name__ == "__main__":
    raise SystemExit(main())

