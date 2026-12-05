# Copyright (c) 2026 nm_health contributors
"""Reading the summary table's rows: any name reads, and an unknown layout raises instead of misfiling."""

import re

import pytest

from nm_health.ingest.summary import SummaryLayoutError, read_summary

COLUMNS = "Inspection Date     Inspection ID Number     Inspection Type     Inspection Status     Page #"
PERMIT = "Food Establishment (Permit # - PT0000001) - Operational Status - Open"
ROW = "  11/16/2026     RT-FOODEST-107750-2026     Routine Food Establishment Inspection     Approved     Pg. 4"


CELL_GAP = re.compile(r"\s{2,}")  # the fixtures space their cells apart by two or more blanks


def rows(text: str) -> list[list[str]]:
    """The table rows the PDF's tags would give for these lines: an empty spacer cell, then each cell."""
    return [["", *CELL_GAP.split(line.strip())] for line in text.split("\n") if line.strip()]


def places(*headers: str) -> list[tuple[str, str]]:
    """The (name, address) each row is filed under, one place block per header."""
    page = "\n\n".join(f"{header}\n{COLUMNS}\n{PERMIT}\n{ROW}" for header in headers)
    return [(r["establishment"]["name"], r["establishment"]["address"]) for r in read_summary(rows(page))]


@pytest.mark.parametrize(
    ("header", "name", "address"),
    [
        pytest.param("CAFÉ PARIS - 100 CENTRAL AVE SW", "CAFÉ PARIS", "100 CENTRAL AVE SW", id="accent"),
        pytest.param("BURGERS @ 5TH / GOLD - 500 GOLD AVE SW", "BURGERS @ 5TH / GOLD", "500 GOLD AVE SW", id="symbols"),
        pytest.param("SALT + SMOKE! - 9 MAIN ST", "SALT + SMOKE!", "9 MAIN ST", id="punctuation"),
        pytest.param("7 - ELEVEN #3 - 123 MAIN ST NE", "7 - ELEVEN #3", "123 MAIN ST NE", id="dash_in_name"),
    ],
)
def test_S1_any_name(header: str, name: str, address: str) -> None:  # noqa: N802 - test ID keeps its code
    """A header reads by its position above the column header, whatever characters the name holds."""
    assert places(header) == [(name, address)]


def test_S2_unreadable_header() -> None:  # noqa: N802 - test ID keeps its code
    """A line above a column header that is not 'NAME - ADDRESS' raises, quoting it, instead of reusing the last place."""
    page = f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}\n{ROW}\n\nNO ADDRESS HERE\n{COLUMNS}\n{ROW}"
    with pytest.raises(SummaryLayoutError, match="'NO ADDRESS HERE'"):
        read_summary(rows(page))


def test_S3_orphan_row() -> None:  # noqa: N802 - test ID keeps its code
    """A row before any place header raises, quoting the row (the Nov 2026 crash was a bare TypeError)."""
    with pytest.raises(SummaryLayoutError, match=r"^week\.pdf: .*RT-FOODEST-107750-2026"):
        read_summary(rows(f"{PERMIT}\n{ROW}"), "week.pdf")


def test_S4_split_header() -> None:  # noqa: N802 - test ID keeps its code
    """A place header at the foot of one page still names the rows under the column header atop the next."""
    page_one, page_two = rows("GOOD CAFE - 1 MAIN ST"), rows(f"{COLUMNS}\n{ROW}")
    assert [r["establishment"]["name"] for r in read_summary(page_one + page_two)] == ["GOOD CAFE"]


def test_S5_blank_page_cell() -> None:  # noqa: N802 - test ID keeps its code
    """WHATABURGER, Dec 2025: a row whose Page # cell the city left blank is still an inspection, with no page."""
    cells = ["", "12/30/2025", "RT-FOODEST-010720-2025", "Routine Food Establishment Inspection", "Approved", ""]
    (record,) = read_summary([*rows(f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}"), cells])
    assert (record["id_num"], record["status"], record["page_num"]) == ("RT-FOODEST-010720-2025", "Approved", None)


def test_S6_empty_type_cell() -> None:  # noqa: N802 - test ID keeps its code
    """An empty cell keeps its column: the status stays the status when the type is blank."""
    cells = ["", "12/30/2025", "PT1", "", "Approved", "7"]
    (record,) = read_summary([*rows(f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}"), cells])
    assert (record["type"], record["status"], record["page_num"]) == ("", "Approved", 7)
