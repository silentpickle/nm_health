# Copyright (c) 2026 nm_health contributors
"""Read the summary table: which place and permit each inspection row belongs to.

The rows come from the PDF's own table tags (nm_health.ingest.pdf_pages.table_rows), one string per cell, so nothing
here depends on spacing, line wrapping or page footers. Every row must be of a known kind: text (one cell), column
header, permit or inspection. Text just above a column header or a permit names the place. An inspection row's cells
are read by the last column header's titles, not by position. Anything else is a SummaryLayoutError, never a row
passed over or filed under the place above.

Why: docs/DESIGN.md#reading-the-pdfs
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TypedDict

COLUMN_HEADER = "Inspection Date"  # first cell of the column-header row above each place's inspections
NAME_END_RE = re.compile(r"(?<=\S)\s*[-\u2013\u2014]\s*(?=\d)")  # a dash, however spaced, before a street number
PERMIT_RE = re.compile(
    r"^(.*?)\(Permit\s*#\s*-\s*([A-Za-z0-9-]+)\)\s*-\s*Operational\s*Status\s*[-–]\s*([A-Za-z]+)",  # noqa: RUF001 - the PDF prints an en dash
    re.IGNORECASE,
)
DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")
PAGE_NUMBER_RE = re.compile(r"\d+")  # the Page # cell reads "4" or "Pg. 4"
PERMIT_MENTION = "(permit"  # a row holding this (any case) is a permit row, read or refused
# Each field an inspection row gives, by its column title in the header row. The page column may be left blank.
REQUIRED_COLUMNS = {
    "date": "Inspection Date",
    "id_num": "Inspection ID Number",
    "type": "Inspection Type",
    "status": "Inspection Status",
}
PAGE_COLUMN = "Page #"

Columns = dict[str, int]  # field -> its cell's index in a row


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


def _name_ends(text: str) -> list[re.Match[str]]:
    """The dashes that could end the name: every one before a digit, or only the spaced ones when there are several."""
    ends = list(NAME_END_RE.finditer(text))
    spaced = [end for end in ends if end[0][0].isspace() and end[0][-1].isspace()]
    return spaced if len(ends) > 1 and spaced else ends


def place_from(cells: list[str], source: str = "") -> SummaryPlace:
    """The place named by the text above its rows; `source` names the report in the error."""
    text = " | ".join(_filled(cells))
    ends = _name_ends(text)
    if not ends:
        msg = f"{source}: Row above a column header is not 'NAME - ADDRESS': {text!r}"
        raise SummaryLayoutError(msg)
    if len(ends) > 1:
        msg = f"{source}: Place row has more than one place where the name could end: {text!r}"
        raise SummaryLayoutError(msg)
    (end,) = ends
    return {"name": text[: end.start()].strip(), "address": text[end.end() :].strip()}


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


def _title(cell: str) -> str:
    return " ".join(cell.split()).casefold()


def columns_from(header: list[str], source: str = "") -> Columns:
    """Where each field sits, from the column-header row's titles; a missing title is a layout error."""
    where = {_title(cell): index for index, cell in enumerate(header) if cell}
    titles = {**REQUIRED_COLUMNS, "page": PAGE_COLUMN}
    columns = {field: where[_title(title)] for field, title in titles.items() if _title(title) in where}
    missing = [title for field, title in REQUIRED_COLUMNS.items() if field not in columns]
    if missing:
        msg = f"{source}: Column header lacks {missing}: {' | '.join(_filled(header))!r}"
        raise SummaryLayoutError(msg)
    return columns


def _cell(cells: list[str], columns: Columns, field: str) -> str:
    index = columns.get(field)
    return cells[index] if index is not None and index < len(cells) else ""


def _is_inspection(cells: list[str]) -> bool:
    filled = _filled(cells)
    return bool(filled) and DATE_RE.match(filled[0]) is not None


def record_from(
    cells: list[str], columns: Columns, place: SummaryPlace | None, permit: SummaryPermit | None, source: str = ""
) -> SummaryRecord:
    """One inspection row's record, its cells read by the column header's titles; no place above it is an error."""
    raw = "  ".join(_filled(cells))
    if place is None:
        msg = f"{source}: Inspection row before any place header: {raw!r}"
        raise SummaryLayoutError(msg)
    if not columns:
        msg = f"{source}: Inspection row before any column header: {raw!r}"
        raise SummaryLayoutError(msg)
    number = PAGE_NUMBER_RE.search(_cell(cells, columns, "page"))
    return {
        "establishment": place,
        "permit": permit,
        "date": _cell(cells, columns, "date"),
        "id_num": _cell(cells, columns, "id_num"),
        "type": _cell(cells, columns, "type"),
        "status": _cell(cells, columns, "status"),
        "page_num": int(number[0]) if number else None,
        "raw": raw,
    }


def _refuse_unread_permit(filled: list[str], source: str) -> None:
    """A row that names a permit but doesn't read as one: its permit and operational status would be lost."""
    if any(PERMIT_MENTION in cell.casefold() for cell in filled):
        msg = f"{source}: Permit row in a form the reader doesn't know: {' | '.join(filled)!r}"
        raise SummaryLayoutError(msg)


@dataclass
class _Table:
    """What has been read so far, and what the next row belongs to."""

    source: str
    place: SummaryPlace | None = None
    permit: SummaryPermit | None = None
    columns: Columns = field(default_factory=dict)
    heading: list[str] = field(default_factory=list)  # a text row not yet known to name a place
    rowless: bool = False  # the place is open and has no inspection rows yet
    records: list[SummaryRecord] = field(default_factory=list)


def _open_place(table: _Table) -> None:
    table.place, table.heading, table.rowless = place_from(table.heading, table.source), [], True


def _on_columns(table: _Table, cells: list[str]) -> None:
    if table.heading or not table.rowless:  # else its permit line, printed first, already opened the place
        _open_place(table)
    table.columns = columns_from(cells, table.source)


def _on_permit(table: _Table, permit: SummaryPermit) -> None:
    if table.heading:
        _open_place(table)
    table.permit = permit


def _on_inspection(table: _Table, cells: list[str]) -> None:
    if table.heading and table.place is not None:
        msg = f"{table.source}: Text just above an inspection row may name its place: {' | '.join(table.heading)!r}"
        raise SummaryLayoutError(msg)
    table.records.append(record_from(cells, table.columns, table.place, table.permit, table.source))
    table.rowless = False


def _read_row(table: _Table, cells: list[str]) -> None:
    filled = _filled(cells)
    if filled[0] == COLUMN_HEADER:
        _on_columns(table, cells)
        return
    permit = permit_from(cells)
    if permit is not None:
        _on_permit(table, permit)
        return
    _refuse_unread_permit(filled, table.source)
    if _is_inspection(cells):
        _on_inspection(table, cells)
        return
    if len(filled) > 1:
        msg = f"{table.source}: Row of a kind the reader doesn't know: {' | '.join(filled)!r}"
        raise SummaryLayoutError(msg)
    table.heading = filled


def read_summary(rows: Iterable[list[str]], source: str = "") -> list[SummaryRecord]:
    """The inspection rows of the summary table, each with its place and the permit listed above it.

    `source` (the report's file name) starts every SummaryLayoutError message, so a failed run names the PDF.

    A permit stays in force until the next permit row, across place headers, as the prototype parser did.
    """
    table = _Table(source)
    for cells in rows:
        if _filled(cells):
            _read_row(table, cells)
    return table.records
