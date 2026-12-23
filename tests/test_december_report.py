# Copyright (c) 2026 nm_health contributors
"""The Dec 13-19, 2026 report: a name typed against its dash, and a place printed without its column header."""

from pathlib import Path

import pytest

from nm_health.ingest.parser import InspectionReportParser, refuse_other_place
from nm_health.ingest.summary import SummaryLayoutError, SummaryRecord
from nm_health.rebuild import read_report

REPORT = Path(__file__).resolve().parent.parent / "data" / "archive" / "2026-12-13_2026-12-19_cd600abc32e9.pdf"
INSPECTIONS = 51  # rows counted by eye on the report's four summary pages
CLOSURES = {("CHENS CHINESE REST INC", "2026-12-15"), ("GENGHIS GRILL", "2026-12-15")}  # by eye, pages 1 and 2


def test_december_report_reads() -> None:
    """Every row, each closure, and the two places the city typed differently."""
    _layout, inspections, problem = read_report(REPORT)
    places = {i.inspection_id: (i.name, i.address) for i in inspections}
    assert (problem, len(inspections)) == ("", INSPECTIONS)
    assert {(i.name, i.date) for i in inspections if "Closure" in i.status} == CLOSURES
    assert places["RT-FOODEST-115531-2026"] == ("Dominic Maestas DBA Pop Pop\u2019s", "6600 MENAUL BLVD NE, 5500")
    assert places["RT-FOODEST-116308-2026"] == ("STRIPES BURRITO CO", "2505 WYOMING BLVD NE")


def test_misfiled_row_refused() -> None:
    """A row filed under a place its detail block doesn't name stops the report, naming both."""
    record = SummaryRecord(
        establishment={"name": "STRIPES BURRITO LLC", "address": "5211 GIBSON BLVD SE"},
        permit=None,
        date="12/16/2026",
        id_num="RT-FOODEST-116308-2026",
        type="Routine Food Establishment Inspection",
        status="Approved",
        page_num=35,
        raw="",
    )
    detail = {"heading": "STRIPES BURRITO LLC - 2505 WYOMING BLVD NE Food Establishment Class C"}
    with pytest.raises(SummaryLayoutError, match="filed under 'STRIPES BURRITO LLC', '5211 GIBSON BLVD SE'"):
        refuse_other_place(record, detail, "week.pdf")


def test_parser_reads_headings() -> None:
    """Each detail block keeps the lines that name its place."""
    parser = InspectionReportParser(REPORT)
    pages = [(number, text) for number, text in enumerate(parser.extract_text_pages(), start=1) if number > len("1234")]
    block = parser._parse_detail_pages(pages)["RT-FOODEST-116308-2026"]  # noqa: SLF001 - the code being tested
    assert "STRIPES BURRITO LLC - 2505 WYOMING BLVD NE" in block["heading"]
