"""Importers fase 2: CAMT.053, bank-CSV, open posten, grootboek."""
from datetime import date
from decimal import Decimal as D

import pytest

from app.enums import OpenPostSoort
from app.importers.administratie import valideer_grootboek, valideer_open_posten
from app.importers.bank import lees_bank_csv, lees_camt
from app.importers.begroting import Sleutels
from app.importers.tabel import ImportFout, datum, lees_tabel

CAMT = b"""<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.02">
 <BkToCstmrStmt>
  <GrpHdr><MsgId>1</MsgId><CreDtTm>2027-01-06T06:00:00</CreDtTm></GrpHdr>
  <Stmt>
   <Id>S1</Id>
   <Acct><Id><IBAN>NL91ABNA0417164300</IBAN></Id></Acct>
   <Bal><Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">100000.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2027-01-05</Dt></Dt></Bal>
   <Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">94250.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2027-01-05</Dt></Dt></Bal>
   <Ntry>
    <Amt Ccy="EUR">1250.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>BOOK</Sts>
    <BookgDt><Dt>2027-01-05</Dt></BookgDt><ValDt><Dt>2027-01-05</Dt></ValDt><AcctSvcrRef>A1</AcctSvcrRef>
    <NtryDtls><TxDtls>
      <Refs><EndToEndId>E2E-42</EndToEndId></Refs>
      <RltdPties><Dbtr><Nm>J. Jansen</Nm></Dbtr><DbtrAcct><Id><IBAN>NL02RABO0123456789</IBAN></Id></DbtrAcct></RltdPties>
      <RmtInf><Ustrd>factuur 2026-0042</Ustrd></RmtInf>
    </TxDtls></NtryDtls>
   </Ntry>
   <Ntry>
    <Amt Ccy="EUR">7000.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>BOOK</Sts>
    <BookgDt><Dt>2027-01-05</Dt></BookgDt><AcctSvcrRef>A2</AcctSvcrRef>
    <NtryDtls>
     <TxDtls><Refs><EndToEndId>NOTPROVIDED</EndToEndId></Refs><AmtDtls><TxAmt><Amt Ccy="EUR">4000.00</Amt></TxAmt></AmtDtls>
      <RltdPties><Cdtr><Nm>Leverancier A</Nm></Cdtr><CdtrAcct><Id><IBAN>NL20INGB0001234567</IBAN></Id></CdtrAcct></RltdPties></TxDtls>
     <TxDtls><Refs><EndToEndId>B-2</EndToEndId></Refs><AmtDtls><TxAmt><Amt Ccy="EUR">3000.00</Amt></TxAmt></AmtDtls>
      <RltdPties><Cdtr><Nm>Leverancier B</Nm></Cdtr></RltdPties></TxDtls>
    </NtryDtls>
   </Ntry>
   <Ntry><Amt Ccy="EUR">5.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>PDNG</Sts><BookgDt><Dt>2027-01-06</Dt></BookgDt></Ntry>
  </Stmt>
 </BkToCstmrStmt>
</Document>"""


def test_camt053_parse():
    [a] = lees_camt(CAMT)
    assert a.iban == "NL91ABNA0417164300"
    assert a.saldi == [(date(2027, 1, 5), D("94250.00"))]             # CLBD wint van OPBD
    assert len(a.regels) == 3                                          # batch gesplitst, PDNG overgeslagen
    r1, r2, r3 = a.regels
    assert (r1.bedrag, r1.tegenpartij_naam, r1.tegenrekening_iban, r1.referentie) == (
        D("1250.00"), "J. Jansen", "NL02RABO0123456789", "E2E-42")
    assert r1.omschrijving == "factuur 2026-0042"
    assert (r2.bedrag, r2.tegenpartij_naam, r2.referentie) == (D("-4000.00"), "Leverancier A", "A2")   # NOTPROVIDED -> bankref
    assert r3.bedrag == D("-3000.00")
    assert sum(r.bedrag for r in a.regels) == D("-5750.00")           # 100.000 -> 94.250


def test_camt_weigert_xxe_en_rommel():
    xxe = b"""<?xml version="1.0"?><!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><Document>&e;</Document>"""
    with pytest.raises(ImportFout):
        lees_camt(xxe)
    with pytest.raises(ImportFout):
        lees_camt(b"<Document><Iets/></Document>")


def test_bank_csv_af_bij():
    csv = ("Datum;Naam;Tegenrekening;Af Bij;Bedrag;Mededelingen;Saldo na\n"
           "05-01-2027;KPN;NL55ABNA0000000001;Af;99,95;abonnement;9900,05\n"
           "06-01-2027;Gemeente;;Bij;1.000,00;subsidie;10900,05\n").encode()
    rijen = lees_tabel(csv, "ing.csv", {"datum", "bedrag"})
    [a] = lees_bank_csv(rijen, iban_standaard="NL91ABNA0417164300")
    assert [r.bedrag for r in a.regels] == [D("-99.95"), D("1000.00")]
    assert a.saldi[-1] == (date(2027, 1, 6), D("10900.05"))


SL = Sleutels({"EFJ": 1}, {(1, "44101"): 7, (1, "16100"): 8}, {"KP100": 100}, {}, {})


def test_open_posten():
    csv = ("soort;relatie_naam;factuurnummer;factuurdatum;vervaldatum;bedrag_open;grootboek;kostenplaats\n"
           "Debiteur;J. Jansen;2026-0042;2026-12-01;2026-12-31;1250;;\n"
           "C;Vattenfall;V-9;15-12-2026;14-01-2027;800,50;44101;KP100\n"
           "X;Fout;;;;abc;99999;\n").encode()
    posten, fouten = valideer_open_posten(lees_tabel(csv, "op.csv", {"soort"}), SL, "EFJ")
    assert [p.soort for p in posten] == [OpenPostSoort.DEBITEUR, OpenPostSoort.CREDITEUR]
    assert posten[1].bedrag_open == D("800.50") and posten[1].account_id == 7 and posten[1].org_unit_id == 100
    assert {f.kolom for f in fouten} == {"soort", "grootboek", "bedrag_open"}


def test_grootboek_debet_credit():
    csv = ("boekdatum;grootboek;kostenplaats;debet;credit;dagboek;boekstuk;omschrijving\n"
           "2027-01-05;44101;KP100;99,95;;MEM;1;KPN\n"
           "2027-01-05;16100;;;99,95;BNK;1;KPN\n").encode()
    regels, fouten = valideer_grootboek(lees_tabel(csv, "gb.csv", {"grootboek"}), SL, "EFJ")
    assert fouten == []
    assert [(r.account_id, r.bedrag) for r in regels] == [(7, D("99.95")), (8, D("-99.95"))]


@pytest.mark.parametrize("v,verwacht", [("2027-01-05", date(2027, 1, 5)), ("05-01-2027", date(2027, 1, 5)),
                                        ("5/1/2027", date(2027, 1, 5)), ("20270105", date(2027, 1, 5)),
                                        ("2027-01-05T10:00:00", date(2027, 1, 5))])
def test_datum(v, verwacht):
    assert datum(v) == verwacht
