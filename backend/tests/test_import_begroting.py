"""Begrotingsimport in het uitwisselformaat (ONTWERP §5.1): parsen en valideren zonder DB."""
from decimal import Decimal as D

import pytest

from app.importers.begroting import (
    AANMAKEN, OVERSLAAN, WEIGEREN, RegelSleutel, Sleutels, bedrag, valideer,
)
from app.importers.tabel import ImportFout, lees_tabel

SLEUTELS = Sleutels(schemas={"EFJ": 1}, rekeningen={(1, "41101"): 11, (1, "81001"): 12},
                    kostenplaatsen={"01AB-100": 100}, kostendragers={"ONDW": 5}, subsidies={})

CSV = (
    "Klepsy begrotingsexport\n"                                   # titelregel boven de kop mag
    "schema;grootboek;kostenplaats;kostendrager;subsidie;jaar;maand;bedrag;looncomponent\n"
    "EFJ;41101;01AB-100;ONDW;;2027;1;-10.000,00;BRUTO\n"
    "EFJ;41101;01AB-100;ONDW;;2027;1;-500;BRUTO\n"                # zelfde sleutel+periode: optellen
    "EFJ;41101;01AB-100;ONDW;;2027;;-9600;vak\n"                  # jaarbedrag -> 12 × -800
    "EFJ;81001;01AB-100;;;2027;;1000;\n"                           # 1000/12 -> 83,33 ×11 + 83,37
    ";;;;;;;;\n"
)


def rijen(tekst=CSV):
    return lees_tabel(tekst.encode(), "begroting.csv", {"schema", "grootboek", "kostenplaats", "jaar", "bedrag"})


def test_parse_en_verdeel_jaarbedrag():
    u = valideer(rijen(), SLEUTELS)
    assert u.fouten == [] and u.regels_gelezen == 4
    bruto = u.bedragen[RegelSleutel(100, 11, "ONDW", None, "BRUTO")]
    assert bruto == {(2027, 1): D("-10500.00")}
    vak = u.bedragen[RegelSleutel(100, 11, "ONDW", None, "VAK")]
    assert len(vak) == 12 and set(vak.values()) == {D("-800.00")}
    baten = u.bedragen[RegelSleutel(100, 12, None, None, None)]
    assert baten[(2027, 1)] == D("83.33") and baten[(2027, 12)] == D("83.37")
    assert sum(baten.values()) == D("1000")


def test_onbekende_sleutels_geven_fout_per_regel_met_voorstel():
    tekst = CSV + "EFJ;99999;01AB-100;;NPO;2027;2;5;\nRGS;41101;XX;;;20x7;13;abc;\n"
    u = valideer(rijen(tekst), SLEUTELS)
    per_regel = {}
    for f in u.fouten:
        per_regel.setdefault(f.regel, []).append(f.kolom)
    assert per_regel[8] == ["grootboek", "subsidie"]          # regel 7 is leeg
    assert per_regel[9] == ["schema", "kostenplaats", "jaar", "maand", "bedrag"]
    assert {f.voorstel for f in u.fouten if f.kolom == "subsidie"} == {"aanmaken"}
    assert u.regels_overgeslagen == u.regels_gelezen        # WEIGEREN: niets importeren


def test_overslaan_en_aanmaken():
    tekst = CSV + "EFJ;41101;01AB-100;;NPO;2027;2;-5;\nEFJ;41101;ONBEKEND;;;2027;2;-5;\n"
    u = valideer(rijen(tekst), SLEUTELS, onbekend=OVERSLAAN)
    assert u.regels_overgeslagen == 2 and len(u.bedragen) == 3
    u = valideer(rijen(tekst), SLEUTELS, onbekend=AANMAKEN)
    assert u.nieuwe_subsidies == {"NPO"} and u.regels_overgeslagen == 1
    assert RegelSleutel(100, 11, None, "NPO", None) in u.bedragen


def test_jaar_buiten_versie():
    u = valideer(rijen(), SLEUTELS, jaren=range(2028, 2032))
    assert {f.kolom for f in u.fouten} == {"jaar"}


@pytest.mark.parametrize("tekst,verwacht", [("12500.00", "12500.00"), ("12.500,00", "12500.00"),
                                            ("-1250,5", "-1250.5"), ("12,500.75", "12500.75"),
                                            ("€ 1.000", "1.000"), (1250.1, "1250.1")])
def test_bedrag_notaties(tekst, verwacht):
    assert bedrag(tekst) == D(verwacht)


def test_kopregel_ontbreekt():
    with pytest.raises(ImportFout):
        lees_tabel(b"a;b\n1;2\n", "x.csv", {"schema"})
