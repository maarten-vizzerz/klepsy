"""Fictieve VO-demodataset: schema en organisatie zijn importeerbaar zonder database-afhankelijke
bronbestanden, en de omvang klopt met de handberekening in app/demo_vo.py."""
from __future__ import annotations

from decimal import Decimal

from app import demo_vo as d


def test_beginbalans_kengetallen():
    b = {nr: Decimal(x) for nr, x in d.BEGINBALANS}
    vlottend = b["13000"] + b["13100"] + b["13900"]                     # 2.370.000
    kort = -sum(b[n] for n in ("16000", "16100", "16200", "16300", "16900"))  # 12.380.000
    vz = -(b["06100"] + b["06200"])                                     # 1.400.000
    activa = sum(x for n, x in b.items() if n[:2] in ("02", "11", "13"))            # 28.020.000
    ev = activa - kort - vz                                             # 14.240.000 (sluitpost)
    assert (vlottend, kort, activa, ev) == (Decimal(2370000), Decimal(12380000), Decimal(28020000), Decimal(14240000))
    assert ((vlottend + b["11000"]) / kort).quantize(Decimal("0.01")) == Decimal("0.68")   # 8,42 / 12,38
    assert ((ev + vz) / activa).quantize(Decimal("0.01")) == Decimal("0.56")              # 15,64 / 28,02


def test_omvang_baten_en_lasten_2027():
    r_tot = sum(Decimal(n * p) for _, _, n, p in d.SCHOLEN)             # 73.430.000
    assert r_tot == Decimal(73430000)
    baten = sum(r_tot * a for _, nr, _, a, _ in d.SCHOOLREGELS if nr[0] == "8")
    lasten = sum(r_tot * a for _, nr, _, a, _ in d.SCHOOLREGELS if nr[0] == "4") + sum(b for *_, b, _ in d.CENTRAAL)
    # baten = 1,059 × R ≈ 77,76 mln; tekort ≈ 1 mln
    assert Decimal(77_000_000) < baten < Decimal(78_500_000)
    assert Decimal(500_000) < -(baten + lasten) < Decimal(1_500_000)


def test_xlsx_formaat():
    import io

    import openpyxl
    ws = openpyxl.load_workbook(io.BytesIO(d.rekeningschema_xlsx())).active
    assert ws.cell(4, 1).value == "Rekeningnummer" and ws.cell(4, 22).value == "D/C-boeking code"
    ws = openpyxl.load_workbook(io.BytesIO(d.organisatie_xlsx())).active
    assert ws.cell(1, 6).value == "Kostenplaats" and ws.cell(ws.max_row, 6).font.color.rgb == "FFFF0000"
