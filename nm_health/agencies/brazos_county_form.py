# Copyright (c) 2026 nm_health contributors
"""Read one Brazos County food inspection report: a ruled one-page form of 47 numbered items.

A report that doesn't agree with itself raises `UnreadableError`. The names signed at the foot are not read.
"""

import io
import re
from datetime import date
from typing import NamedTuple

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from nm_health.agencies.collect import Row

TITLES = tuple(f"{kind} Food Establishment Inspection Report" for kind in ("Retail", "Mobile"))
ITEMS = range(1, 48)  # the form's numbered items
MARK_CELLS = 5  # OUT, IN, NO, NA and COS stand just left of an item's text
PRIORITY_LAST, FOUNDATION_LAST = 20, 33  # items up to these are worth 3 and 2 points, the rest 1
PRIORITY_POINTS, FOUNDATION_POINTS, CORE_POINTS = 3, 2, 1
FULL_SCORE = 100
UNSCORED = ("NS", "PS")  # printed where the score goes; the report explains neither
TICK, REPEAT = "✓", "*"
ITEM = re.compile(r"(\d{1,2})\.\s+(\S.*)", re.DOTALL)
FOLLOW_UP = re.compile(r"Follow-Up:\s*(✓?)\s*Yes\s*(✓?)\s*No")
STREET_CITY_ZIP = re.compile(r"(.*?),\s*TX,\s*(.*?),?\s*(\d{5})(?:-\d{4})?")

Cells = list[str | None]
Item = tuple[int, str, list[str], str]  # number, text, marks, repeat column


class UnreadableError(Exception):
    """The report can't be read with certainty; the message says why."""


class Expected(NamedTuple):
    """What the county's list and history say of the report."""

    permit: str
    day: date


def read_report(body: bytes, expected: Expected) -> Row:
    """The report's score, follow-up, address and marked items, checked against each other."""
    rows, printed = _page(body)
    if not any(title in printed for title in TITLES):
        msg = "not the county's inspection report"
        raise UnreadableError(msg)
    _expect_header(rows, expected)
    items = sorted(item for row in rows for item in _items(row))
    score = _score(rows)
    _expect_answers(items, score)
    findings = [finding for finding in (_finding(*item) for item in items) if finding]
    _expect_points(score, findings)
    return {"Score": score, "FollowUp": _follow_up(rows), **_where(rows), "Findings": findings}


def _page(body: bytes) -> tuple[list[Cells], str]:
    """The one page's table rows, and all it prints."""
    try:
        with pdfplumber.open(io.BytesIO(body)) as pdf:
            page = _only(pdf.pages)
            rows = [row for table in page.extract_tables() for row in table]
            return rows, page.extract_text()
    except PdfminerException as error:
        msg = "not a PDF that opens"
        raise UnreadableError(msg) from error


def _only(pages: list[Page]) -> Page:
    if len(pages) != 1:
        msg = f"{len(pages)} pages, and only the first is a form we know"
        raise UnreadableError(msg)
    return pages[0]


def _labelled(rows: list[Cells], label: str) -> str:
    """What the one cell with the label prints after it, on one line; a long name can spill in before it."""
    found = [cell for row in rows for cell in row if cell and label in cell]
    if len(found) != 1:
        msg = f"{len(found)} cells labelled {label!r}"
        raise UnreadableError(msg)
    return " ".join(found[0].partition(label)[2].split())


def _expect_header(rows: list[Cells], expected: Expected) -> None:
    printed = _labelled(rows, "Date:"), _labelled(rows, "License/Permit#:")
    listed = f"{expected.day:%m/%d/%Y}", expected.permit
    if printed != listed:
        msg = f"the report is of {printed}, listed as {listed}"
        raise UnreadableError(msg)


def _expect_answers(items: list[Item], score: str) -> None:
    """All 47 items answered, once each; some may be missing or blank if a score tells what is marked out."""
    numbers = [number for number, _, _, _ in items]
    answered = [number for number, _, marks, _ in items if any(marks)]
    if len(set(numbers)) != len(numbers) or not set(numbers) <= set(ITEMS):
        msg = f"items numbered {numbers}"
        raise UnreadableError(msg)
    if answered != list(ITEMS) and not score.isdigit():
        msg = f"{len(answered)} items answered, not {len(ITEMS)}, and no score to check them by"
        raise UnreadableError(msg)


def _items(row: Cells) -> list[Item]:
    """Each numbered item on the row: its number, text, marks and repeat column."""
    found = []
    for at, cell in enumerate(row):
        item = ITEM.fullmatch(cell or "")
        if item and at >= MARK_CELLS:
            marks = [(mark or "").strip() for mark in row[at - MARK_CELLS : at]]
            repeat = next((after for after in row[at + 1 :] if after is not None), "")
            found.append((int(item[1]), " ".join(item[2].split()), marks, repeat.strip()))
    return found


def _points(number: int) -> int:
    if number <= PRIORITY_LAST:
        return PRIORITY_POINTS
    return FOUNDATION_POINTS if number <= FOUNDATION_LAST else CORE_POINTS


def _finding(number: int, printed: str, marks: list[str], repeat: str) -> Row | None:
    """The item as a violation; None when it is marked any other way, or not at all."""
    out, *others, corrected = marks
    answers = [out, *others]
    if sum(map(bool, answers)) > 1 or any(mark not in ("", TICK) for mark in (*others, corrected)):
        msg = f"item {number} isn't marked one way: {marks}"
        raise UnreadableError(msg)
    if repeat not in ("", REPEAT, TICK):
        msg = f"item {number}: {repeat!r} in the repeat column"
        raise UnreadableError(msg)
    if not out:
        if corrected or repeat:
            msg = f"item {number} is marked corrected or repeat but not out"
            raise UnreadableError(msg)
        return None
    if out != str(_points(number)):
        msg = f"item {number} is out with {out!r}, not {_points(number)} points"
        raise UnreadableError(msg)
    flags = [word for word, mark in (("Corrected on site.", corrected), ("Repeat violation.", repeat)) if mark]
    return {"Code": str(number), "Text": printed, "Note": " ".join(flags), "Points": _points(number)}


def _header_row(rows: list[Cells]) -> list[str]:
    """The row that holds the follow-up boxes and, last, the score."""
    found = [row for row in rows if any((cell or "").startswith("Follow-Up:") for cell in row)]
    if len(found) != 1:
        msg = "no one row holds the follow-up and score"
        raise UnreadableError(msg)
    return [cell.strip() for cell in found[0] if cell and cell.strip()]


def _score(rows: list[Cells]) -> str:
    printed = _header_row(rows)[-1]
    if not (printed.isdigit() or printed in UNSCORED):
        msg = f"the score reads {printed!r}"
        raise UnreadableError(msg)
    return printed


def _expect_points(score: str, findings: list[Row]) -> None:
    marked = sum(finding["Points"] for finding in findings)
    if score.isdigit() and int(score) != FULL_SCORE - marked:
        msg = f"scored {score}, but {marked} points are marked"
        raise UnreadableError(msg)


def _follow_up(rows: list[Cells]) -> bool:
    boxes = next(FOLLOW_UP.match(cell) for cell in _header_row(rows) if cell.startswith("Follow-Up:"))
    if boxes is None or boxes[1] == boxes[2]:
        msg = "follow-up isn't marked yes or no"
        raise UnreadableError(msg)
    return bool(boxes[1])


def _where(rows: list[Cells]) -> Row:
    printed = _labelled(rows, "Physical Address:")
    parts = STREET_CITY_ZIP.fullmatch(printed)
    if parts is None:
        return {"Address": printed, "City": "", "Zip": ""}
    return {"Address": parts[1], "City": parts[2].strip(" ,").title(), "Zip": parts[3]}
