"""Bankafschriften: CAMT.053 (ISO 20022, alle gangbare versies) en een generieke CSV.

CAMT: per <Stmt> de IBAN, het eindsaldo (CLBD, anders ITBD/PRCD) en de posten (<Ntry>).
Een batchpost met meerdere <TxDtls> met eigen bedrag wordt in afzonderlijke mutaties gesplitst.
Tegenpartij: bij bijschrijving (CRDT) de debiteur, bij afschrijving (DBIT) de crediteur.
XML wordt met defusedxml gelezen (bankbestanden zijn onbetrouwbare invoer).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from defusedxml import ElementTree as ET

from .begroting import bedrag as parse_bedrag
from .tabel import ImportFout, Rij, datum, kolom


@dataclass(frozen=True)
class BankRegel:
    boekdatum: date
    bedrag: Decimal
    valutadatum: date | None = None
    tegenrekening_iban: str | None = None
    tegenpartij_naam: str | None = None
    omschrijving: str | None = None
    referentie: str = ""

    @property
    def omschrijving_hash(self) -> str:
        return hashlib.sha256((self.omschrijving or "").encode()).hexdigest()

    @property
    def dedup(self) -> tuple:
        return (self.boekdatum, self.bedrag, self.referentie, self.omschrijving_hash)


@dataclass
class Afschrift:
    iban: str
    saldi: list[tuple[date, Decimal]] = field(default_factory=list)
    regels: list[BankRegel] = field(default_factory=list)


def _lokaal(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _kind(el, *pad):
    for naam in pad:
        if el is None:
            return None
        el = next((c for c in el if _lokaal(c.tag) == naam), None)
    return el


def _kinderen(el, naam):
    return [c for c in el if _lokaal(c.tag) == naam] if el is not None else []


def _tekst(el, *pad) -> str | None:
    e = _kind(el, *pad)
    return e.text.strip() if e is not None and e.text and e.text.strip() else None


def _bedrag(el) -> Decimal:
    if el is None or not el.text:
        raise ImportFout("CAMT: bedrag ontbreekt")
    return Decimal(el.text.strip())


def _iso(s: str | None) -> date | None:
    return date.fromisoformat(s[:10]) if s else None


def lees_camt(data: bytes) -> list[Afschrift]:
    try:
        root = ET.fromstring(data)
    except Exception as e:  # defusedxml-fouten (entities/DTD) en parsefouten
        raise ImportFout(f"Geen leesbaar CAMT.053-bestand: {e.__class__.__name__}") from None
    bk = _kind(root, "BkToCstmrStmt")
    if bk is None:
        raise ImportFout("Geen CAMT.053 (BkToCstmrStmt ontbreekt)")
    uit = []
    for stmt in _kinderen(bk, "Stmt"):
        iban = _tekst(stmt, "Acct", "Id", "IBAN")
        if not iban:
            raise ImportFout("CAMT: afschrift zonder IBAN")
        a = Afschrift(iban.replace(" ", "").upper())
        saldi = {}
        for bal in _kinderen(stmt, "Bal"):
            tp = _tekst(bal, "Tp", "CdOrPrtry", "Cd")
            d = _iso(_tekst(bal, "Dt", "Dt") or _tekst(bal, "Dt", "DtTm"))
            if tp in ("CLBD", "ITBD", "PRCD") and d:
                b = _bedrag(_kind(bal, "Amt"))
                if _tekst(bal, "CdtDbtInd") == "DBIT":
                    b = -b
                # CLBD (eindsaldo) heeft voorrang; PRCD/ITBD alleen als er op die datum niets beters is
                if tp == "CLBD" or d not in saldi:
                    saldi[d] = b
        a.saldi = sorted(saldi.items())
        for n in _kinderen(stmt, "Ntry"):
            if _tekst(n, "Sts") in ("PDNG", "INFO") or _tekst(n, "Sts", "Cd") in ("PDNG", "INFO"):
                continue
            teken = Decimal(-1) if _tekst(n, "CdtDbtInd") == "DBIT" else Decimal(1)
            boek = _iso(_tekst(n, "BookgDt", "Dt") or _tekst(n, "BookgDt", "DtTm"))
            valuta = _iso(_tekst(n, "ValDt", "Dt") or _tekst(n, "ValDt", "DtTm"))
            if boek is None:
                raise ImportFout("CAMT: post zonder boekdatum")
            txs = [tx for d in _kinderen(n, "NtryDtls") for tx in _kinderen(d, "TxDtls")]
            met_bedrag = [tx for tx in txs if _kind(tx, "AmtDtls", "TxAmt", "Amt") is not None or _kind(tx, "Amt") is not None]
            splitsen = len(txs) > 1 and len(met_bedrag) == len(txs)
            for tx in (txs if splitsen else [txs[0] if txs else None]):
                if splitsen:
                    el = _kind(tx, "AmtDtls", "TxAmt", "Amt")
                    b = _bedrag(el if el is not None else _kind(tx, "Amt"))   # Element-waarheid: altijd 'is None'!
                    tx_teken = Decimal(-1) if (_tekst(tx, "CdtDbtInd") or _tekst(n, "CdtDbtInd")) == "DBIT" else Decimal(1)
                else:
                    b, tx_teken = _bedrag(_kind(n, "Amt")), teken
                tegen = "Dbtr" if tx_teken > 0 else "Cdtr"
                naam = _tekst(tx, "RltdPties", tegen, "Nm") or _tekst(tx, "RltdPties", tegen, "Pty", "Nm")
                iban_t = _tekst(tx, "RltdPties", tegen + "Acct", "Id", "IBAN")
                ustrd = " ".join(e.text.strip() for e in _kinderen(_kind(tx, "RmtInf"), "Ustrd") if e.text) if tx is not None else ""
                strd = _tekst(tx, "RmtInf", "Strd", "CdtrRefInf", "Ref")
                oms = " ".join(x for x in (ustrd, strd, _tekst(n, "AddtlNtryInf")) if x) or None
                ref = _tekst(tx, "Refs", "EndToEndId") or _tekst(n, "AcctSvcrRef") or ""
                if ref == "NOTPROVIDED":
                    ref = _tekst(n, "AcctSvcrRef") or ""
                a.regels.append(BankRegel(boek, tx_teken * b, valuta, iban_t.replace(" ", "").upper() if iban_t else None,
                                          naam, oms, ref[:140]))
        uit.append(a)
    if not uit:
        raise ImportFout("CAMT: geen afschriften gevonden")
    return uit


CSV_VERPLICHT = {"datum", "bedrag"}


def lees_bank_csv(rijen: list[Rij], iban_standaard: str | None = None) -> list[Afschrift]:
    """Generieke CSV: datum, bedrag (+ = bij), [iban (eigen rekening), tegenrekening, naam,
    omschrijving, referentie, valutadatum, saldo_na]. Ook kolommen 'af'/'bij' of 'af_bij' (Af/Bij)."""
    per_iban: dict[str, Afschrift] = {}
    fouten = []
    for r in rijen:
        w = r.waarden
        try:
            iban = str(kolom(w, "iban", "rekening", "eigen_rekening") or iban_standaard or "").replace(" ", "").upper()
            if not iban:
                raise ValueError("eigen IBAN ontbreekt (kolom 'iban' of kies een bankrekening)")
            b = parse_bedrag(kolom(w, "bedrag", "amount"))
            ab = str(kolom(w, "af_bij", "af/bij", "debet/credit") or "").strip().lower()
            if ab in ("af", "d", "debet", "debit"):
                b = -abs(b)
            elif ab in ("bij", "c", "credit"):
                b = abs(b)
            regel = BankRegel(datum(kolom(w, "datum", "boekdatum", "date")), b, datum(kolom(w, "valutadatum", "rentedatum")),
                              (str(kolom(w, "tegenrekening", "tegenrekening_iban") or "").replace(" ", "").upper() or None),
                              kolom(w, "naam", "tegenpartij", "naam_tegenpartij", "naam_/_omschrijving"),
                              kolom(w, "omschrijving", "mededelingen", "description"),
                              str(kolom(w, "referentie", "kenmerk", "end_to_end_id") or "")[:140])
        except (ValueError, InvalidOperation) as e:
            fouten.append(f"regel {r.regelnummer}: {e or 'ongeldige waarde'}")
            continue
        a = per_iban.setdefault(iban, Afschrift(iban))
        a.regels.append(regel)
        saldo_na = kolom(w, "saldo_na", "saldo_na_mutatie", "saldo")
        if saldo_na not in (None, ""):
            a.saldi.append((regel.boekdatum, parse_bedrag(saldo_na)))
    if fouten:
        raise ImportFout("; ".join(fouten[:20]) + (f" … (+{len(fouten) - 20})" if len(fouten) > 20 else ""))
    for a in per_iban.values():        # laatste saldo per dag
        a.saldi = sorted(dict(a.saldi).items())
    return list(per_iban.values())
