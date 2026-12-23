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
    return [(r["establishment"]["name"], r["establishment"]["address"]) for r in read_summary(rows(page)).records]


def aside(text: str) -> list[tuple[str, tuple[str, ...], str]]:
    """What was set aside of these lines: the place as printed, its inspection IDs, and why."""
    found = read_summary(rows(text)).set_aside
    return [(a.printed, tuple(row.split("  ")[1] for row in a.rows), a.why) for a in found]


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
    """A place row that is not 'NAME - ADDRESS' is set aside with its rows; the places around it still read."""
    page = "\n".join(
        f"{name}\n{COLUMNS}\n{PERMIT}\n{ROW}" for name in ("A - 1 MAIN ST", "NO ADDRESS HERE", "B - 2 MAIN ST")
    )
    assert [r["establishment"]["name"] for r in read_summary(rows(page)).records] == ["A", "B"]
    assert aside(page) == [
        ("NO ADDRESS HERE", ("RT-FOODEST-107750-2026",), "the row naming the place is not 'NAME - ADDRESS'")
    ]


def test_S3_orphan_row() -> None:  # noqa: N802 - test ID keeps its code
    """A row before any place header raises, quoting the row (the Nov 2026 crash was a bare TypeError)."""
    with pytest.raises(SummaryLayoutError, match=r"^week\.pdf: .*RT-FOODEST-107750-2026"):
        read_summary(rows(f"{PERMIT}\n{ROW}"), "week.pdf")


def test_S4_split_header() -> None:  # noqa: N802 - test ID keeps its code
    """A place header at the foot of one page still names the rows under the column header atop the next."""
    page_one, page_two = rows("GOOD CAFE - 1 MAIN ST"), rows(f"{COLUMNS}\n{ROW}")
    assert [r["establishment"]["name"] for r in read_summary(page_one + page_two).records] == ["GOOD CAFE"]


def test_S5_blank_page_cell() -> None:  # noqa: N802 - test ID keeps its code
    """WHATABURGER, Dec 2025: a row whose Page # cell the city left blank is still an inspection, with no page."""
    cells = ["", "12/30/2025", "RT-FOODEST-010720-2025", "Routine Food Establishment Inspection", "Approved", ""]
    (record,) = read_summary([*rows(f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}"), cells]).records
    assert (record["id_num"], record["status"], record["page_num"]) == ("RT-FOODEST-010720-2025", "Approved", None)


def test_S6_empty_type_cell() -> None:  # noqa: N802 - test ID keeps its code
    """An empty cell keeps its column: the status stays the status when the type is blank."""
    cells = ["", "12/30/2025", "PT1", "", "Approved", "7"]
    (record,) = read_summary([*rows(f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}"), cells]).records
    assert (record["type"], record["status"], record["page_num"]) == ("", "Approved", 7)


@pytest.mark.parametrize(
    ("header", "name", "address"),
    [
        pytest.param(
            "DBA Pop Pop\u2019s- 6600 MENAUL BLVD NE, 5500",
            "DBA Pop Pop\u2019s",
            "6600 MENAUL BLVD NE, 5500",
            id="tight_left",
        ),
        pytest.param("GOOD CAFE -1 MAIN ST", "GOOD CAFE", "1 MAIN ST", id="tight_right"),
        pytest.param(
            "158-159 TABASCO- 4401 ALAMEDA BLVD NE", "158-159 TABASCO", "4401 ALAMEDA BLVD NE", id="number_tight_left"
        ),
        pytest.param("GOOD CAFE \u2013 1 MAIN ST", "GOOD CAFE", "1 MAIN ST", id="en_dash"),
        pytest.param(
            "FASTINOS-PT0115516 - 3723 4TH ST NW", "FASTINOS-PT0115516", "3723 4TH ST NW", id="dash_before_letter"
        ),
        pytest.param("COCOA - 10000 COORS BLVD NW, B-5", "COCOA", "10000 COORS BLVD NW, B-5", id="dash_in_unit"),
        pytest.param(
            "158-159 TABASCO - 4401 ALAMEDA BLVD NE", "158-159 TABASCO", "4401 ALAMEDA BLVD NE", id="dash_in_number"
        ),
    ],
)
def test_S7_dash_forms(header: str, name: str, address: str) -> None:  # noqa: N802 - test ID keeps its code
    """The name ends at the only dash with a blank beside it and a street number after it, whichever dash it is."""
    assert places(header) == [(name, address)]


TWO_ENDS = "the row naming the place has more than one dash that could end the name"
NO_END = "the row naming the place is not 'NAME - ADDRESS'"


@pytest.mark.parametrize(
    ("header", "why"),
    [
        pytest.param("NMR - 4th ST, LLC - 5502 4TH ST NW", TWO_ENDS, id="two_spaced"),
        pytest.param("NMR - 4th ST, LLC- 5502 4TH ST NW", TWO_ENDS, id="spaced_and_tight"),
        pytest.param("158-159 TABASCO, 4401 ALAMEDA BLVD NE", NO_END, id="only_inside_word"),
        pytest.param("GOOD CAFE-1 MAIN ST", NO_END, id="tight_both"),
    ],
)
def test_S8_unsure_dash(header: str, why: str) -> None:  # noqa: N802 - test ID keeps its code
    """No dash, or two, that could end the name: set aside, never guessed."""
    page = f"{header}\n{COLUMNS}\n{PERMIT}\n{ROW}"
    assert (places(header), aside(page)) == ([], [(header, ("RT-FOODEST-107750-2026",), why)])


def test_S9_headerless_place() -> None:  # noqa: N802 - test ID keeps its code
    """STRIPES BURRITO CO, Dec 2026: a place printed without its column header is not filed under the place above."""
    text = f"BURRITO LLC - 5211 GIBSON BLVD SE\n{COLUMNS}\n{PERMIT}\n{ROW}\nBURRITO CO - 2505 WYOMING BLVD NE\n{PERMIT}\n{ROW}"
    assert [r["establishment"]["address"] for r in read_summary(rows(text)).records] == [
        "5211 GIBSON BLVD SE",
        "2505 WYOMING BLVD NE",
    ]


def test_S10_text_above_row() -> None:  # noqa: N802 - test ID keeps its code
    """Text just above an inspection row, with no permit or column header between, may be a place: set aside."""
    page = f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}\n{PERMIT}\n{ROW}\nOTHER CAFE - 2 MAIN ST\n{ROW}\n{ROW}"
    ids = ("RT-FOODEST-107750-2026",) * 2
    assert aside(page) == [("OTHER CAFE - 2 MAIN ST", ids, "text just above an inspection row may name its place")]


def test_S11_unknown_row() -> None:  # noqa: N802 - test ID keeps its code
    """A row of no known kind (here a date in a new form) is set aside: passed over, its inspection would vanish."""
    page = f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}\n{PERMIT}\n{ROW}\n{ROW.replace('11/16/2026', 'Nov 16, 2026')}"
    why = "a row of a kind the reader doesn't know"
    assert aside(page) == [("GOOD CAFE - 1 MAIN ST", ("RT-FOODEST-107750-2026",), why)]


CLOSED = "Closure Re-Inspection Required"


def test_S12_cell_missing() -> None:  # noqa: N802 - test ID keeps its code
    """A cell left out of the tags shifts the rest: read by title, the closure would become the type, the page the status."""
    cells = ["", "12/15/2026", "RT-1", CLOSED, "4"]
    reading = read_summary([*rows(f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}"), cells])
    (doubt,) = reading.set_aside
    assert (reading.records, doubt.closures, doubt.why) == ([], 1, "the row has 5 cells under a header of 6")


def test_S13_blank_status() -> None:  # noqa: N802 - test ID keeps its code
    """An inspection without a status says nothing we can show as a result."""
    cells = ["", "12/15/2026", "RT-1", "Routine", "", "4"]
    (doubt,) = read_summary([*rows(f"GOOD CAFE - 1 MAIN ST\n{COLUMNS}"), cells]).set_aside
    assert doubt.why == "the row's Inspection Status is blank"


# ---------- The city changes the table's layout: read it right, or refuse it ----------

HEADER_CELLS = ["", "Inspection Date", "Inspection ID Number", "Inspection Type", "Inspection Status", "Page #"]
INSPECTION_CELLS = ["", "11/16/2026", "RT-1", "Routine Food Establishment Inspection", "Approved", "Pg. 4"]
PLACE_CELLS = ["", "GOOD CAFE - 1 MAIN ST"]
PERMIT_CELLS = ["", PERMIT]


def read(header: list[str], row: list[str], permit: list[str] = PERMIT_CELLS) -> list[tuple[str, str, int | None]]:
    """(type, status, page) of each inspection row under one place with this header."""
    records = read_summary([PLACE_CELLS, header, permit, row], "week.pdf").records
    return [(r["type"], r["status"], r["page_num"]) for r in records]


def test_R1_header_renamed() -> None:  # noqa: N802 - test ID keeps its code
    """A renamed first column title: a row of no known kind refuses, quoting it, rather than being passed over."""
    header = ["", "Date of Inspection", *HEADER_CELLS[2:]]
    with pytest.raises(SummaryLayoutError, match="Row of a kind the reader doesn't know: 'Date of Inspection"):
        read(header, INSPECTION_CELLS)


def test_R2_column_inserted() -> None:  # noqa: N802 - test ID keeps its code
    """A new column between type and status: cells are read by title, so the status stays the status."""
    header = [*HEADER_CELLS[:4], "Score", *HEADER_CELLS[4:]]
    row = [*INSPECTION_CELLS[:4], "92", *INSPECTION_CELLS[4:]]
    assert read(header, row) == [("Routine Food Establishment Inspection", "Approved", 4)]


def test_R3_columns_reordered() -> None:  # noqa: N802 - test ID keeps its code
    """Status printed before type: still read by title."""
    header = [*HEADER_CELLS[:3], HEADER_CELLS[4], HEADER_CELLS[3], HEADER_CELLS[5]]
    row = [*INSPECTION_CELLS[:3], INSPECTION_CELLS[4], INSPECTION_CELLS[3], INSPECTION_CELLS[5]]
    assert read(header, row) == [("Routine Food Establishment Inspection", "Approved", 4)]


def test_R4_title_missing() -> None:  # noqa: N802 - test ID keeps its code
    """A column header without "Inspection Status" refuses, naming it."""
    with pytest.raises(SummaryLayoutError, match="lacks \\['Inspection Status'\\]"):
        read([*HEADER_CELLS[:4], HEADER_CELLS[5]], INSPECTION_CELLS)


def test_R5_permit_reworded() -> None:  # noqa: N802 - test ID keeps its code
    """A permit row in a new wording sets its place aside: read silently, its permit and operational status are lost."""
    permit = ["", "Food Establishment (Permit Number PT1), status Open"]
    (doubt,) = read_summary([PLACE_CELLS, HEADER_CELLS, permit, INSPECTION_CELLS], "week.pdf").set_aside
    assert (doubt.printed, doubt.rows) == ("GOOD CAFE - 1 MAIN ST", ("  ".join(INSPECTION_CELLS[1:]),))
    assert "Permit Number PT1" in doubt.why


def test_R6_title_spacing() -> None:  # noqa: N802 - test ID keeps its code
    """Titles match whatever their case and spacing."""
    header = ["", "Inspection Date", "INSPECTION ID  NUMBER", "inspection type", "Inspection  Status", "Page #"]
    assert read(header, INSPECTION_CELLS) == [("Routine Food Establishment Inspection", "Approved", 4)]
