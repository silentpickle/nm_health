# Copyright (c) 2026 nm_health contributors
"""Reading the city's PDFs with pdfplumber: page decoration never reaches the text or the table rows."""

from pathlib import Path

import pytest

from nm_health.ingest.parser import InspectionReportParser
from nm_health.ingest.pdf_pages import joined, page_texts, table_rows

ARCHIVE = Path(__file__).resolve().parent.parent / "data" / "archive"
FOOTER_REPORT = ARCHIVE / "2026-11-22_2026-11-28_1e6428afa08a.pdf"  # its first footer splits a place from its rows
FIRST_PAGE = 1
SECOND_PAGE = 2


def test_footer_left_out_of_page_text() -> None:
    """The 'Page 1 of 22' footer is marked as page decoration, so the page text never holds it."""
    (text,) = page_texts(FOOTER_REPORT, [FIRST_PAGE])
    assert "of 22" not in text
    assert "Peter Defries Corp DBA Dion's - 10010 COORS BYPASS NW" in text


def test_table_rows_run_across_the_page_break() -> None:
    """The place at the foot of page 1 is followed directly by its column headers atop page 2."""
    rows = [[cell for cell in row if cell] for row in table_rows(FOOTER_REPORT, [FIRST_PAGE, SECOND_PAGE])]
    place = rows.index(["Peter Defries Corp DBA Dion's - 10010 COORS BYPASS NW"])
    assert rows[place + 1][0] == "Inspection Date"


def test_footer_report_files_dions_rows_under_dions() -> None:
    """Nov 22-28 2026, the report that stopped the site: Dion's complaint inspection is filed under Dion's."""
    parsed = InspectionReportParser(FOOTER_REPORT).parse()
    names = {
        i["establishment_name"] for i in parsed["inspections"] if i["inspection_id_num"] == "COM-FOODES-110862-2026"
    }
    assert names == {"Peter Defries Corp DBA Dion's"}


def char(text: str, top: float, height: float = 8.0) -> dict[str, float | str]:
    """One character as pdfplumber gives it."""
    return {"text": text, "top": top, "bottom": top + height}


@pytest.mark.parametrize(
    ("lines", "read"),
    [
        pytest.param([("Closure", 0), ("Required", 10)], "Closure Required", id="wrapped_words"),
        pytest.param([("RT-FOODEST-", 0), ("1001-2026", 10)], "RT-FOODEST-1001-2026", id="wrapped_at_hyphen"),
        pytest.param([("PT", 0), ("1", 3)], "PT1", id="raised_digit"),
    ],
)
def test_wrapped_cell_text(lines: list[tuple[str, float]], read: str) -> None:
    """Text that wraps inside a cell keeps its words apart, but a number broken at its hyphen stays whole."""
    chars = [char(letter, top) for text, top in lines for letter in text]
    assert "".join(joined(chars)) == read
