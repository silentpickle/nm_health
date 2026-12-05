# Copyright (c) 2026 nm_health contributors
"""Read the summary table: which place and permit each inspection row belongs to.

The rows come from the PDF's own table tags (nm_health.ingest.pdf_pages.table_rows), one string per cell, so nothing
here depends on spacing, line wrapping or page footers. A place's header is the row just above each "Inspection Date |
Inspection ID Number | ..." column-header row (permit rows in between are passed over). A row in that position that is
not "NAME - ADDRESS", or an inspection row before any place, raises SummaryLayoutError instead of filing rows under the
wrong place.
"""

import re
from collections.abc import Iterable
from typing import TypedDict

COLUMN_HEADER = "Inspection Date"  # first cell of the column-header row above each place's inspections
# The name runs to the first " - " that is followed by a street number: "7 - ELEVEN - 123 MAIN" keeps "7 - ELEVEN".
PLACE_RE = re.compile(r"^(?P<name>\S.*?)\s+-\s+(?P<address>\d.*)$")
PERMIT_RE = re.compile(
    r"^(.*?)\(Permit\s*#\s*-\s*([A-Za-z0-9-]+)\)\s*-\s*Operational\s*Status\s*[-–]\s*([A-Za-z]+)",  # noqa: RUF001 - the PDF prints an en dash
    re.IGNORECASE,
)
DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
PAGE_NUMBER_RE = re.compile(r"\d+")  # the Page # cell reads "4" or "Pg. 4"
INSPECTION_CELLS = 5  # date, inspection ID, type, status, page


class SummaryLayoutError(ValueError):
    """The summary table is laid out in a way the reader does not know; the message quotes the line."""


class SummaryPlace(TypedDict):
    """A place header: 'NAME - ADDRESS'."""

    name: str
    address: str


class SummaryPermit(TypedDict):
    """A permit line under a place."""

    permit_type: str
    permit_number: str
    operational_status: str


class SummaryRecord(TypedDict):
    """One inspection row, with the place and permit listed above it."""

    establishment: SummaryPlace
    permit: SummaryPermit | None
    date: str
    id_num: str
    type: str
    status: str
    page_num: int | None
    raw: str


def _filled(cells: list[str]) -> list[str]:
    return [cell for cell in cells if cell]


def place_from(cells: list[str], source: str = "") -> SummaryPlace:
    """The place named by the row above a column header; `source` names the report in the error."""
    filled = _filled(cells)
    match = PLACE_RE.match(filled[0]) if len(filled) == 1 else None
    if match is None:
        msg = f"{source}: Row above a column header is not 'NAME - ADDRESS': {' | '.join(filled)!r}"
        raise SummaryLayoutError(msg)
    return {"name": match["name"].strip(), "address": match["address"].strip()}


def permit_from(cells: list[str]) -> SummaryPermit | None:
    """The permit a row announces, or None when it is not a permit row."""
    filled = _filled(cells)
    match = PERMIT_RE.match(filled[0]) if len(filled) == 1 else None
    if match is None:
        return None
    return {
        "permit_type": match.group(1).strip(),
        "permit_number": match.group(2).strip(),
        "operational_status": match.group(3).strip(),
    }


def _first_filled(cells: list[str]) -> int:
    """Where a row's first non-empty cell is: the table starts each row with an empty spacer cell."""
    return next(index for index, cell in enumerate(cells) if cell)


def _is_inspection(cells: list[str]) -> bool:
    filled = _filled(cells)
    return bool(filled) and DATE_RE.match(filled[0]) is not None


def record_from(
    cells: list[str], place: SummaryPlace | None, permit: SummaryPermit | None, source: str = ""
) -> SummaryRecord:
    """One inspection row's record; a row with no place above it is a layout error."""
    raw = "  ".join(_filled(cells))
    if place is None:
        msg = f"{source}: Inspection row before any place header: {raw!r}"
        raise SummaryLayoutError(msg)
    start = _first_filled(cells)
    date, id_num, kind, status, page = (cells[start:] + [""] * INSPECTION_CELLS)[:INSPECTION_CELLS]
    number = PAGE_NUMBER_RE.search(page)
    return {
        "establishment": place,
        "permit": permit,
        "date": date,
        "id_num": id_num,
        "type": kind,
        "status": status,
        "page_num": int(number[0]) if number else None,
        "raw": raw,
    }


def read_summary(rows: Iterable[list[str]], source: str = "") -> list[SummaryRecord]:
    """The inspection rows of the summary table, each with its place and the permit listed above it.

    `source` (the report's file name) starts every SummaryLayoutError message, so a failed run names the PDF.

    A permit stays in force until the next permit row, across place headers, as the prototype parser did.
    """
    records: list[SummaryRecord] = []
    place: SummaryPlace | None = None
    permit: SummaryPermit | None = None
    previous: list[str] = []
    for cells in rows:
        filled = _filled(cells)
        if not filled:
            continue
        if filled[0] == COLUMN_HEADER:
            place = place_from(previous, source)
            continue
        row_permit = permit_from(cells)
        if row_permit is not None:
            permit = row_permit
            continue
        previous = cells  # permit rows are skipped: a permit may sit between a place and its column header
        if _is_inspection(cells):
            records.append(record_from(cells, place, permit, source))
    return records
