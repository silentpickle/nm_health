# Copyright (c) 2026 nm_health contributors
"""Read one State of Ohio food inspection report: a drawn form with typed X marks and ruled tables.

The file says it is tagged but holds no tags, so this goes by the drawn boxes, table cells and ink colours.
A report that doesn't agree with itself raises `UnreadableError`. Names of people and license holders are not read.
"""

import io
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.table import Table
from pdfplumber.utils.exceptions import PdfminerException

from nm_health.agencies.collect import Row
from nm_health.viewmodel import redact

ITEMS = frozenset(range(1, 67))  # the form's numbered items
REVIEW_ITEMS = {35, 36, 37}  # control points, process review and variance: written up in the notes, not as rows
ANSWERS = ("IN", "OUT", "N/A", "N/O")
BOX_MOST = 12  # a check box is narrower and lower than this, in points
ANSWER_WIDTH = 16  # an answer's letters start within this far right of its box, in points
LINE_SLACK = 4  # words this close in height are on one line
BLACK = (0.0, 0.0, 0.0)  # the form's own print
BLUE = (0.0, 0.0, 1.0)  # what the inspector typed
COLUMNS = ["Item No.", "Code Section", "Priority Level", "Comment", "COS", "R"]
LEVELS = {"C": True, "NC": False}  # critical, non-critical
COMMENT_COLUMN = 3
HEADING = "Observations and Corrective Actions"  # repeated inside the table when it runs over pages
SIGNATURES = "Person in Charge:"  # a table drawn against the signature boxes runs on into them
FOOTER_WORD = "Saved"
ATTEMPT_WORD = "attempt"
STANDARD = "Standard"
# What in the inspector's notes may tell of a closure or suspension; the rest of them isn't saved.
CLOSING = re.compile(
    r"(?<![-\w])(?:clos(?:e|ed|es|ing|ure|ures)|cease\w*|cessation|re-?open\w*)\b|suspen|revok|imminent",
    re.IGNORECASE,
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")

Box = tuple[float, float, float, float]
Obj = dict[str, Any]


class UnreadableError(Exception):
    """The report can't be read with certainty; the message says why."""


@dataclass(frozen=True)
class Sheet:
    """What one page holds."""

    labelled: list[tuple[str, str]]  # form cells printed as a label over its value
    marks: list[tuple[int, str, bool]]  # item number, answer, ticked
    rows: list[list[str]]  # observation rows: item, code, level, rule, note, corrected, repeat
    notes: str  # the inspector's text outside every table
    printed: str
    numbers: list[str]  # the numbers in the footer


def read_report(body: bytes, pdf_date: date, numbers: Sequence[str]) -> Row:
    """The report's rows, checked against its date and its inspection and place numbers."""
    sheets = _sheets(body)
    _expect_whole(sheets, numbers)
    _expect_date(sheets, pdf_date)
    marks = _checklist(sheets)
    rows = [row for sheet in sheets for row in sheet.rows]
    notes = " ".join(sheet.notes for sheet in sheets if sheet.notes)
    kind = _one_value(sheets[1:], "type of inspection")
    blank = not rows and not any(ticked for _, _, ticked in marks)
    if blank and ATTEMPT_WORD in notes.casefold():
        return {"Attempt": True}
    _expect_marked(marks, rows)
    return {
        "Name": _name(sheets),
        **_where(sheets),
        "Kind": kind,
        "Unmarked": blank and STANDARD in kind,  # a complaint or follow-up need not mark any
        "Findings": [_finding(row) for row in rows],
        "Said": [redact(sentence) for sentence in SENTENCE_END.split(notes) if CLOSING.search(sentence)],
    }


def _sheets(body: bytes) -> list[Sheet]:
    try:
        with pdfplumber.open(io.BytesIO(body)) as pdf:
            return [_sheet(page) for page in pdf.pages]
    except PdfminerException as error:
        msg = "not a PDF that opens"
        raise UnreadableError(msg) from error


def _sheet(page: Page) -> Sheet:
    tables = page.find_tables()
    cells = [cell for table in tables for cell in _cells(table)]
    words = page.extract_words()
    return Sheet(
        labelled=[_label_value(text) for _, text in cells if "\n" in text],
        marks=_marks(page, [(box, int(text)) for box, text in cells if _is_item(text)]),
        rows=[row for table in tables for row in _rows(page, table)],
        notes=_notes(page, [table.bbox for table in tables]),
        printed=page.extract_text(),
        numbers=_footer_numbers(words),
    )


def _cells(table: Table) -> Iterable[tuple[Box, str]]:
    for row, texts in zip(table.rows, table.extract(), strict=True):
        yield from ((box, text or "") for box, text in zip(row.cells, texts, strict=True) if box)


def _is_item(text: str) -> bool:
    return text.isdigit() and int(text) in ITEMS


def _label_value(text: str) -> tuple[str, str]:
    label, _, value = text.partition("\n")
    return label.rstrip(":").casefold(), " ".join(value.split())


def _middle(thing: Obj) -> tuple[float, float]:
    return (thing["x0"] + thing["x1"]) / 2, (thing["top"] + thing["bottom"]) / 2


def _inside(thing: Obj, box: Box) -> bool:
    x, y = _middle(thing)
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _marks(page: Page, numbers: list[tuple[Box, int]]) -> list[tuple[int, str, bool]]:
    """Every answer box of a numbered item."""
    crosses = [char for char in page.chars if char["text"] == "X"]
    found = []
    for rect in page.rects:
        if not rect["stroke"] or rect["fill"] or max(rect["width"], rect["height"]) >= BOX_MOST:
            continue
        answer = _answer(rect, page.chars)
        item = _item(rect, numbers)
        if answer and item:
            box = (rect["x0"], rect["top"], rect["x1"], rect["bottom"])
            found.append((item, answer, any(_inside(cross, box) for cross in crosses)))
    return found


def _answer(rect: Obj, chars: list[Obj]) -> str:
    """The answer printed right of the box; "" for a box that isn't an item's answer."""
    height = _middle(rect)[1]
    beside = sorted(
        (
            char
            for char in chars
            if rect["x1"] - 1 <= char["x0"] < rect["x1"] + ANSWER_WIDTH and abs(_middle(char)[1] - height) < LINE_SLACK
        ),
        key=lambda char: char["x0"],
    )
    printed = "".join(char["text"] for char in beside).strip()
    return next((answer for answer in ANSWERS if printed.startswith(answer)), "")


def _item(rect: Obj, numbers: list[tuple[Box, int]]) -> int:
    """The number in the nearest number cell left of the box, on its row; 0 when there is none."""
    height = _middle(rect)[1]
    left = [(box[2], item) for box, item in numbers if box[1] <= height <= box[3] and box[2] <= rect["x0"] + 1]
    return max(left)[1] if left else 0


def _rows(page: Page, table: Table) -> Iterable[list[str]]:
    """The rows under the observation table's column titles, the form's words apart from the inspector's."""
    texts = table.extract()
    titles = next((n for n, row in enumerate(texts) if [cell for cell in row if cell] == COLUMNS), None)
    if titles is None:
        return
    columns = [n for n, cell in enumerate(texts[titles]) if cell]
    for row, cells in zip(table.rows[titles + 1 :], texts[titles + 1 :], strict=True):
        first = cells[0] or ""
        if first.startswith(SIGNATURES):
            return
        if not any(cells) or first.startswith(HEADING) or [cell for cell in cells if cell] == COLUMNS:
            continue
        item, code, level, _, corrected, repeat = (" ".join((cells[n] or "").split()) for n in columns)
        comment = row.cells[columns[COMMENT_COLUMN]]
        if comment is None:
            msg = "an observation row without a comment cell"
            raise UnreadableError(msg)
        yield [item, code, level, _ink(page, comment, BLACK), _ink(page, comment, BLUE), corrected, repeat]


def _ink(page: Page, box: Box, colour: tuple[float, ...]) -> str:
    """The cell's text of one colour, on one line."""
    one_colour = page.crop(box).filter(lambda thing: thing.get("non_stroking_color") == colour)
    return " ".join(one_colour.extract_text().split())


def _notes(page: Page, tables: list[Box]) -> str:
    loose = page.filter(
        lambda thing: thing.get("non_stroking_color") == BLUE and not any(_inside(thing, box) for box in tables)
    )
    return " ".join(loose.extract_text().split())


def _footer_numbers(words: list[Obj]) -> list[str]:
    saved = next((word for word in words if word["text"] == FOOTER_WORD), None)
    if saved is None:
        return []
    line = (word for word in words if abs(word["top"] - saved["top"]) < LINE_SLACK and word["x0"] < saved["x0"])
    return [word["text"] for word in line if word["text"].isdigit()]


def _expect_whole(sheets: list[Sheet], numbers: Sequence[str]) -> None:
    """Every page is here, and each footer after the first names this inspection and place."""
    for count, sheet in enumerate(sheets, 1):
        if f"pg {count} of {len(sheets)}" not in sheet.printed:
            msg = f"page {count} of {len(sheets)} isn't numbered so"
            raise UnreadableError(msg)
    if len(sheets) == 1 or any(not set(numbers) <= set(sheet.numbers) for sheet in sheets[1:]):
        msg = "the footers don't name this inspection and place"
        raise UnreadableError(msg)


def _values(sheets: list[Sheet], label: str) -> set[str]:
    return {value for sheet in sheets for found, value in sheet.labelled if found == label}


def _one_value(sheets: list[Sheet], label: str) -> str:
    """What the report prints under the label, the same wherever it does."""
    values = _values(sheets, label)
    if len(values) != 1:
        msg = f"{len(values)} different values under {label!r}"
        raise UnreadableError(msg)
    return values.pop()


def _name(sheets: list[Sheet]) -> str:
    """The place's name as the first page has it; the later pages may cut it short."""
    label = "name of facility"
    name = _one_value(sheets[:1], label)
    if not all(name.startswith(value) for value in _values(sheets, label)):
        return _one_value(sheets, label)
    return name


def _expect_date(sheets: list[Sheet], pdf_date: date) -> None:
    printed = _one_value(sheets, "date")
    if printed != f"{pdf_date:%m/%d/%Y}":
        msg = f"dated {printed}, listed as {pdf_date}"
        raise UnreadableError(msg)


def _checklist(sheets: list[Sheet]) -> list[tuple[int, str, bool]]:
    """The answer boxes of all 66 items, at most one of each ticked."""
    marks = [mark for sheet in sheets for mark in sheet.marks]
    offered = {item for item, answer, _ in marks if answer == "OUT"}
    if offered != ITEMS:
        msg = f"found the boxes of {len(offered)} items, not {len(ITEMS)}"
        raise UnreadableError(msg)
    ticked = [item for item, _, mark in marks if mark]
    if len(ticked) != len(set(ticked)):
        msg = "an item has two answers ticked"
        raise UnreadableError(msg)
    return marks


def _expect_marked(marks: list[tuple[int, str, bool]], rows: list[list[str]]) -> None:
    """The items ticked OUT are the items written up."""
    out = {item for item, answer, ticked in marks if ticked and answer == "OUT"}
    for item, code, level, rule, *_ in rows:
        if not (_is_item(item) and code and level in LEVELS and rule):
            msg = f"a row lacks its item, code, level or rule (item {item!r})"
            raise UnreadableError(msg)
    written = {int(row[0]) for row in rows}
    if written - out or out - written - REVIEW_ITEMS:
        msg = f"marked out: {sorted(out)}; written up: {sorted(written)}"
        raise UnreadableError(msg)


def _where(sheets: list[Sheet]) -> Row:
    """The address and city line of the first page; a mobile unit may print neither."""
    city, _, zip_code = _one_value(sheets[:1], "city/state/zip code").rpartition("OH")
    return {"Address": _one_value(sheets[:1], "address"), "City": city.strip(), "Zip": zip_code.strip()}


def _finding(row: list[str]) -> Row:
    _, code, level, rule, note, corrected, repeat = row
    flags = [word for word, mark in (("Corrected on site.", corrected), ("Repeat violation.", repeat)) if mark]
    return {"Code": code, "Text": rule, "Note": redact(" ".join([note, *flags]).strip()), "Serious": LEVELS[level]}
