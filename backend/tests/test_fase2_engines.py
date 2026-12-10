"""Fase 2-engines met handgerekende voorbeelden: verplichtingen, netting, open posten, matching."""
from datetime import date
from decimal import Decimal as D

from app.engines.kasstroom_generator import genereer
from app.engines.matching import ContractM, GrootboekM, Mutatie, OpenPostM, Regel, classificeer
from app.engines.netting import OPEN_POST, REALISATIE, VERPLICHTING, OpenPost, Opmaker, net, open_post_kasstromen
from app.engines.typen import Kasstroom, Patroon
from app.engines.verplichtingen import Contract, contract_kasstromen
from app.enums import AccountType, ClassificatieBron, Frequentie, Herkomst, OpenPostSoort, PatroonSoort

from .fabriek import lijn, maanden, patroon, toewijzing

PEIL = date(2027, 1, 15)


def ks(datum, bedrag, account=4, org=100, detail=""):
    return Kasstroom(datum, D(bedrag), Herkomst.BEGROTING, 1, account, org, detail=detail)


# --------------------------------------------------------------------------- #
# Verplichtingen
# --------------------------------------------------------------------------- #
def test_contract_maandtermijnen_met_indexatie():
    # schoonmaak 2.000/mnd vanaf 1-11-2026, 3 % indexatie per januari, betaald de 1e
    c = Contract(1, 4, AccountType.KOSTEN, D("2000"), date(2026, 11, 1), date(2027, 2, 28),
                 patroon=Patroon(PatroonSoort.VAST_TERMIJN, betaaldag=1), indexatie_pct=D("0.03"), indexatiemaand=1)
    s = [(k.datum, k.bedrag) for k in contract_kasstromen(c, date(2028, 12, 31))]
    # nov, dec: -2.000; jan, feb 2027: -2.060 (1 jan 2027 = Nieuwjaar -> 4 jan)
    assert s == [(date(2026, 11, 2), D("-2000.00")), (date(2026, 12, 1), D("-2000.00")),
                 (date(2027, 1, 4), D("-2060.00")), (date(2027, 2, 1), D("-2060.00"))]


def test_contract_energievoorschot_met_afrekening():
    # 2027: voorschot 1.000/mnd (12.000), verwacht 14.400 -> afrekening -2.400, 3 mnd na boekjaar
    p = Patroon(PatroonSoort.VOORSCHOT_MET_AFREKENING, frequentie=Frequentie.MAAND, betaaldag=1,
                afreken_vertraging_maanden=3)
    c = Contract(2, 6, AccountType.KOSTEN, D("1000"), date(2027, 1, 1), date(2027, 12, 31), patroon=p,
                 verwacht_jaarbedrag=D("14400"))
    s = contract_kasstromen(c, date(2029, 1, 1))
    assert len([k for k in s if k.detail == "termijn"]) == 12
    afr = [k for k in s if k.detail == "afrekening"]
    assert [(k.datum, k.bedrag) for k in afr] == [(date(2028, 3, 1), D("-2400.00"))]
    assert all(k.herkomst == Herkomst.VERPLICHTING for k in s)


def test_contract_open_einde_tot_horizon_zonder_halve_afrekening():
    p = Patroon(PatroonSoort.VOORSCHOT_MET_AFREKENING, frequentie=Frequentie.KWARTAAL, afrekenmaand=12)
    c = Contract(3, 6, AccountType.KOSTEN, D("300"), date(2027, 1, 1), None, patroon=p, verwacht_jaarbedrag=D("1000"))
    s = contract_kasstromen(c, date(2027, 6, 30))
    assert [k.detail for k in s] == ["termijn", "termijn"]      # jan en apr; 2027 nog niet compleet


# --------------------------------------------------------------------------- #
# Netting
# --------------------------------------------------------------------------- #
def test_netting_realisatie_maakt_begroting_op():
    # januari begroot -10.000 (salaris 25-01); vóór de peildatum al -4.000 gerealiseerd -> rest -6.000
    begroot = [ks(date(2027, 1, 25), "-10000"), ks(date(2027, 2, 25), "-10000")]
    r = net(begroot, [Opmaker(date(2027, 1, 10), D("-4000"), REALISATIE, 4, 100)], PEIL)
    assert [(k.datum, k.bedrag) for k in r.kasstromen] == [(date(2027, 1, 25), D("-6000")),
                                                           (date(2027, 2, 25), D("-10000"))]
    assert r.opgemaakt == {REALISATIE: D("-4000")}


def test_netting_nooit_voorbij_nul_en_ander_teken():
    begroot = [ks(date(2027, 3, 1), "-1000")]
    r = net(begroot, [Opmaker(date(2027, 3, 5), D("-1500"), VERPLICHTING, 4)], PEIL)   # zonder org = wildcard
    assert r.kasstromen == []                          # max(0, ...) met teken
    r = net(begroot, [Opmaker(date(2027, 3, 5), D("200"), REALISATIE, 4)], PEIL)       # teruggave
    assert [k.bedrag for k in r.kasstromen] == [D("-1000")]   # wordt niet groter dan begroot


def test_netting_wildcard_verdeelt_naar_rato():
    # opmaker zonder kostenplaats: -300 over A (-1.000) en B (-2.000) -> -100 / -200
    begroot = [ks(date(2027, 3, 1), "-1000", org=100), ks(date(2027, 3, 1), "-2000", org=200)]
    r = net(begroot, [Opmaker(date(2027, 3, 9), D("-300"), OPEN_POST, 4)], PEIL)
    assert sorted(k.bedrag for k in r.kasstromen) == [D("-1800"), D("-900")]


def test_netting_verstreken_vervalt_of_inhaal():
    # 5-01 begroot -500 (vóór peildatum 15-01), niets gerealiseerd
    begroot = [ks(date(2027, 1, 5), "-500"), ks(date(2027, 1, 20), "-700")]
    r = net(begroot, [], PEIL)
    assert [k.bedrag for k in r.kasstromen] == [D("-700")] and r.vervallen == D("-500")
    r = net(begroot, [], PEIL, inhaal=True)
    # inhaal: naar eerste werkdag na de peildatum (15-01 vr -> 18-01 ma)
    assert [(k.datum, k.bedrag) for k in r.kasstromen] == [(date(2027, 1, 18), D("-500")), (date(2027, 1, 20), D("-700"))]
    assert r.ingehaald == D("-500")


def test_netting_cel_met_meerdere_stromen_restcent():
    # cel -100 = 3 stromen; opgemaakt -10 -> rest -90 naar rato: -30/-30/-30
    begroot = [ks(date(2027, 2, 1), "-33.33"), ks(date(2027, 2, 15), "-33.33"), ks(date(2027, 2, 26), "-33.34")]
    r = net(begroot, [Opmaker(date(2027, 2, 2), D("-10"), REALISATIE, 4, 100)], PEIL)
    assert sum(k.bedrag for k in r.kasstromen) == D("-90.00")


def test_open_posten_als_kasstroom():
    posten = [OpenPost(1, OpenPostSoort.DEBITEUR, D("500"), date(2027, 2, 1)),
              OpenPost(2, OpenPostSoort.CREDITEUR, D("800"), date(2026, 12, 1)),      # vervallen
              OpenPost(3, OpenPostSoort.CREDITEUR, D("100"), date(2027, 3, 1), verwachte_betaaldatum=date(2027, 4, 6))]
    s = {k.herkomst_id: (k.datum, k.bedrag, k.detail) for k in open_post_kasstromen(posten, PEIL, vervallen_dagen=14)}
    assert s[1] == (date(2027, 2, 1), D("500"), "open post")
    assert s[2] == (date(2027, 1, 29), D("-800"), "open post (vervallen)")     # 15-01 + 14 = 29-01 (vr)
    assert s[3][0] == date(2027, 4, 6)


def test_generator_plus_netting_energie_contract_vervangt_begroting():
    # begroting energie -1.200/mnd; contract voorschot -1.000/mnd vervangt de begroting:
    # rest per maand = -200 (het nog niet gecontracteerde deel blijft verwacht)
    p = patroon(1, PatroonSoort.GELIJK_MAAND, betaaldag=1)
    res = genereer([lijn(1, "4330", maanden(-1200))], [toewijzing(1, 1, groep=43)], {1: p})
    c = Contract(9, 6, AccountType.KOSTEN, D("1000"), date(2027, 1, 1), date(2027, 12, 31),
                 patroon=Patroon(PatroonSoort.VAST_TERMIJN, betaaldag=1), org_unit_id=100)
    stromen = contract_kasstromen(c, date(2028, 1, 1))
    opm = [Opmaker(k.datum, k.bedrag, VERPLICHTING, k.account_id, k.org_unit_id) for k in stromen]
    r = net(res.kasstromen, opm, date(2026, 12, 31))
    assert {k.bedrag for k in r.kasstromen} == {D("-200")} and len(r.kasstromen) == 12


# --------------------------------------------------------------------------- #
# Matching
# --------------------------------------------------------------------------- #
def test_matching_volgorde_en_bronnen():
    muts = [
        Mutatie(1, 1, date(2027, 1, 5), D("1250.00"), "NL02RABO0123456789", "Ouder J. Jansen", "factuur 2026-0042"),
        Mutatie(2, 1, date(2027, 1, 6), D("-1000.00"), "NL20INGB0001234567", "Vattenfall", "voorschot jan"),
        Mutatie(3, 1, date(2027, 1, 7), D("-99.95"), "NL55ABNA0000000001", "KPN", "abonnement"),
        Mutatie(4, 1, date(2027, 1, 8), D("-45.00"), None, "Bol.com", "bestelling 123"),
        Mutatie(5, 1, date(2027, 1, 9), D("-7.00"), None, "Onbekend BV", "?"),
        Mutatie(6, 1, date(2027, 1, 9), D("1250.00"), None, "Iemand anders", "zonder bewijs"),
    ]
    posten = [OpenPostM(10, OpenPostSoort.DEBITEUR, D("1250"), "2026-0042", "J. Jansen", 1300, 100)]
    contracten = [ContractM(20, "NL20 INGB 0001 2345 67", D("1020"), 4330, 100)]    # 1.000 binnen 5 %
    grootboek = [GrootboekM(30, date(2027, 1, 7), D("99.95"), 4410, org_unit_id=200),
                 GrootboekM(31, date(2027, 1, 7), D("-99.95"), 1100, is_liquide=True)]
    regels = [Regel(41, 20, 4420, tegenpartij_bevat="bol"), Regel(40, 10, 4421, omschrijving_regex=r"bestelling \d+")]
    c = {x.mutatie_id: x for x in classificeer(muts, posten, contracten, grootboek, regels)}
    assert c[1].open_post_id == 10 and c[1].account_id == 1300
    assert c[2].verplichting_id == 20 and c[2].account_id == 4330
    assert c[3].bron == ClassificatieBron.GROOTBOEK and (c[3].account_id, c[3].org_unit_id) == (4410, 200)
    assert c[4].regel_id == 40 and c[4].account_id == 4421          # laagste prioriteit eerst
    assert c[5].bron == ClassificatieBron.ONBEKEND
    assert c[6].bron == ClassificatieBron.ONBEKEND                  # zelfde bedrag, geen bewijs: geen gok


def test_matching_grootboek_niet_uniek_geen_gok():
    muts = [Mutatie(1, 1, date(2027, 1, 7), D("-50"))]
    gb = [GrootboekM(1, date(2027, 1, 7), D("50"), 4410), GrootboekM(2, date(2027, 1, 7), D("50"), 4420)]
    assert classificeer(muts, grootboek=gb)[0].bron == ClassificatieBron.ONBEKEND


def test_netting_org_eenheid_geldt_voor_alles_eronder():
    # contract op school 10 maakt kostenplaatsen 100 (onder 10) op, niet 200 (onder 20)
    begroot = [ks(date(2027, 3, 1), "-1000", org=100), ks(date(2027, 3, 1), "-1000", org=200)]
    paden = {100: (1, 10, 100), 200: (1, 20, 200)}
    r = net(begroot, [Opmaker(date(2027, 3, 31), D("-400"), VERPLICHTING, 4, 10)], PEIL, org_paden=paden)
    assert sorted((k.org_unit_id, k.bedrag) for k in r.kasstromen) == [(100, D("-600")), (200, D("-1000"))]
    # zonder boom: exact, dus niets opgemaakt
    r = net(begroot, [Opmaker(date(2027, 3, 31), D("-400"), VERPLICHTING, 4, 10)], PEIL)
    assert sum(k.bedrag for k in r.kasstromen) == D("-2000")
