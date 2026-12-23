# Copyright (c) 2026 nm_health contributors
"""Read the summary table: which place and permit each inspection row belongs to.

The rows come from the PDF's own table tags (nm_health.ingest.pdf_pages.table_rows), one string per cell, so nothing
here depends on spacing, line wrapping or page footers. Every row must be of a known kind: text (one cell), column
header, permit or inspection. Text just above a column header or a permit names the place. An inspection row's cells
are read by the last column header's titles, not by position. What can't be read for sure is set aside, as printed:
the one row, or the one place with all its rows. SummaryLayoutError is for a table whose layout isn't known at all.
Nothing is passed over, or filed under the place above.

Why: docs/DESIGN.md#reading-the-pdfs
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import NamedTuple, TypedDict

from nm_health.model import SetAside

COLUMN_HEADER = "Inspection Date"  # first cell of the column-header row above each place's inspections
# A dash that could end a place's name: a street number after it, and a blank on one side at least. One inside a word
# ("158-159 TABASCO", unit "B-5") never does.
NAME_END_RE = re.compile(r"(?<=\S)(?:\s+[-\u2013\u2014]\s*|[-\u2013\u2014]\s+)(?=\d)")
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


class SummaryReading(NamedTuple):
    """The table's inspections, and what was set aside because it couldn't be read for sure."""

    records: list[SummaryRecord]
    set_aside: list[SetAside]


def _filled(cells: list[str]) -> list[str]:
    return [cell for cell in cells if cell]


def _place_problem(ends: list[re.Match[str]]) -> str:
    if not ends:
        return "the row naming the place is not 'NAME - ADDRESS'"
    return "the row naming the place has more than one dash that could end the name" if len(ends) > 1 else ""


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


def _printed(cells: list[str]) -> str:
    return "  ".join(_filled(cells))


def _row_problem(cells: list[str], columns: Columns, width: int) -> str:
    """Why a row's cells can't be told apart, or "": a missing cell would shift every later one into its neighbour."""
    if len(cells) != width:
        return f"the row has {len(cells)} cells under a header of {width}"
    blank = [REQUIRED_COLUMNS[field] for field in ("id_num", "status") if not _cell(cells, columns, field)]
    return f"the row's {blank[0]} is blank" if blank else ""


def record_from(cells: list[str], columns: Columns, place: SummaryPlace, permit: SummaryPermit | None) -> SummaryRecord:
    """One inspection row's record, its cells read by the column header's titles."""
    number = PAGE_NUMBER_RE.search(_cell(cells, columns, "page"))
    return {
        "establishment": place,
        "permit": permit,
        "date": _cell(cells, columns, "date"),
        "id_num": _cell(cells, columns, "id_num"),
        "type": _cell(cells, columns, "type"),
        "status": _cell(cells, columns, "status"),
        "page_num": int(number[0]) if number else None,
        "raw": _printed(cells),
    }


@dataclass
class _Doubt:
    """A place that can't be read for sure: its rows gather here until the next place."""

    printed: str
    why: str
    rows: list[str] = field(default_factory=list)


@dataclass
class _Table:
    """What has been read so far, and what the next row belongs to."""

    source: str
    printed: str = ""  # the open place as printed; "" before the first
    place: SummaryPlace | None = None
    permit: SummaryPermit | None = None
    columns: Columns = field(default_factory=dict)
    width: int = 0  # cells in the last column header
    heading: str = ""  # a text row not yet known to name a place
    rowless: bool = False  # the place is open and has no inspection rows yet
    records: list[SummaryRecord] = field(default_factory=list)
    doubts: list[_Doubt] = field(default_factory=list)
    doubt: _Doubt | None = None  # the open place's, when it can't be read for sure


def _refuse(table: _Table, what: str, printed: str) -> None:
    msg = f"{table.source}: {what}: {printed!r}"
    raise SummaryLayoutError(msg)


def _doubt_place(table: _Table, printed: str, why: str) -> None:
    table.printed, table.place, table.doubt = printed, None, _Doubt(printed, why)
    table.doubts.append(table.doubt)


def _open_place(table: _Table) -> None:
    text, table.heading, table.rowless = table.heading, "", True
    ends = list(NAME_END_RE.finditer(text))
    if problem := _place_problem(ends):
        _doubt_place(table, text, problem)
        return
    (end,) = ends
    table.printed, table.doubt = text, None
    table.place = {"name": text[: end.start()].strip(), "address": text[end.end() :].strip()}


def _on_columns(table: _Table, cells: list[str]) -> None:
    if table.heading or not table.rowless:  # else its permit line, printed first, already opened the place
        _open_place(table)
    table.columns, table.width = columns_from(cells, table.source), len(cells)


def _on_permit(table: _Table, cells: list[str], permit: SummaryPermit | None) -> None:
    if table.heading:
        _open_place(table)
    table.permit = permit
    if permit is None:  # its rows would lose their permit and operational status, or keep the last place's
        _doubt_place(table, table.printed, f"its permit row is in a form the reader doesn't know: {_printed(cells)!r}")


def _on_inspection(table: _Table, cells: list[str]) -> None:
    printed = _printed(cells)
    if not table.printed:
        _refuse(table, "Inspection row before any place header", printed)
    if not table.columns:
        _refuse(table, "Inspection row before any column header", printed)
    if table.heading:
        _doubt_place(table, table.heading, "text just above an inspection row may name its place")
        table.heading = ""
    table.rowless = False
    if table.doubt is not None:
        table.doubt.rows.append(printed)
        return
    if problem := _row_problem(cells, table.columns, table.width):
        table.doubts.append(_Doubt(table.printed, problem, [printed]))
        return
    if table.place is not None:
        table.records.append(record_from(cells, table.columns, table.place, table.permit))


def _on_unknown(table: _Table, cells: list[str]) -> None:
    if not table.columns:
        _refuse(table, "Row of a kind the reader doesn't know", " | ".join(_filled(cells)))
    table.doubts.append(
        _Doubt(table.heading or table.printed, "a row of a kind the reader doesn't know", [_printed(cells)])
    )


def _read_row(table: _Table, cells: list[str]) -> None:
    filled, permit = _filled(cells), permit_from(cells)
    if filled[0] == COLUMN_HEADER:
        _on_columns(table, cells)
    elif permit is not None or any(PERMIT_MENTION in cell.casefold() for cell in filled):
        _on_permit(table, cells, permit)
    elif _is_inspection(cells):
        _on_inspection(table, cells)
    elif len(filled) > 1:
        _on_unknown(table, cells)
    else:
        table.heading = filled[0]


def read_summary(rows: Iterable[list[str]], source: str = "") -> SummaryReading:
    """The inspection rows of the summary table, each with its place and the permit listed above it.

    `source` (the report's file name) starts every SummaryLayoutError message, so a failed run names the PDF.

    A permit stays in force until the next permit row, across place headers, as the prototype parser did.
    """
    table = _Table(source)
    for cells in rows:
        if _filled(cells):
            _read_row(table, cells)
    return SummaryReading(table.records, [SetAside(d.printed, tuple(d.rows), d.why) for d in table.doubts if d.rows])
