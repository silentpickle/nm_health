# Copyright (c) 2026 nm_health contributors
"""Read one San Bernardino County inspection report (a Crystal Reports PDF with no tags).

It goes by what the page draws: the header's ruled cells, the checklist's ruled rows and red marks, and a filled
bar over each item. The county has two forms. The scored one (CAL CODE) marks its items on page one, so the marks,
the items and the score must agree. The other (RETAIL FOOD PROTECTION) is for unscored visits, whose count of
violations the county's history states. A report that doesn't agree raises `UnreadableError`. Names of people and
the overall comments are not read.
"""

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from nm_health.agencies.collect import Row
from nm_health.viewmodel import redact

SCORED_FORM = "CAL CODE OFFICIAL INSPECTION REPORT"
VISIT_FORM = "RETAIL FOOD PROTECTION - OFFICIAL INSPECTION REPORT"
VISIT_FORMS = (
    VISIT_FORM,
    "WHOLESALE FOOD - OFFICIAL INSPECTION REPORT",
    "TFF/CFM/SWAP MEET - OFFICIAL INSPECTION REPORT",
    "MOBILE FOOD FACILITIES AND STREET VENDORS - OFFICIAL INSPECTION REPORT",
)
# The same layout for what isn't a food inspection, though the county lists it under a food place.
OTHER_PROGRAMS = (
    "NATURAL BATHING PLACES & SLIDES - OFFICIAL INSPECTION REPORT",
    "RETAIL FOOD PLAN CHECK - OFFICIAL PLAN REVIEW REPORT",
    "CAMPS - OFFICIAL INSPECTION REPORT",
    "HOTELS/MOTELS - OFFICIAL INSPECTION REPORT",
    "BODY ART - OFFICIAL INSPECTION REPORT",
)
FORM_TITLE = re.compile(r"\bOFFICIAL (?:INSPECTION|PLAN REVIEW) REPORT\b")
BLANK_FORM = "the county posted a blank form"
FULL_SCORE = 100
BAR_WIDTH, BAR_HEIGHT = 500, 10  # a section's filled title bar is wider and taller than this, in points
MARK_FONT, CROSS = "Wingdings2", "X"
RED = (1.0, 0.0, 0.0)
POINTS_SIZE = 12  # the points are printed larger than this
COMMENT_LEFT = 188  # the inspector's words start right of this, the reference column left of it
LABEL_LEFT = 60  # a description's label starts left of this
FOOTER_LEFT = 60
NEAR = 2  # words this close above a label are on its line
ITEM_NUMBER = re.compile(r"^(\d{1,2})\. ")
SCORED_BAR = re.compile(r"^(\d{1,2})\. (.+)$")
VISIT_BAR = re.compile(r"^(1\d[A-Z]\d{3}) (.+)$")
FOOTER_START = re.compile(r"^5\d{3}$")  # the form's number opens the footer
COUNTED = re.compile(r"^(\d+) violations?$")
COMMENTS = "Comments:"
VIOLATION_LABEL, NOTE_LABEL = "Violation Description:", "Description:"
MAJOR = ("MAJOR", "CRITICAL")  # by the form

Obj = dict[str, Any]


class UnreadableError(Exception):
    """The report can't be read with certainty; the message says why."""


class OtherProgramError(Exception):
    """The report isn't of a food inspection; the message is its title."""


@dataclass(frozen=True)
class Expected:
    """What the county's history says of this report."""

    serial: str
    day: date
    place: str  # the facility's number
    score: str  # "94.00", or "2 violations" for an unscored visit


@dataclass
class Section:
    """One titled bar and what is printed under it, up to the next bar."""

    title: str
    major: bool
    comment: list[str] = field(default_factory=list)
    points: list[int] = field(default_factory=list)
    label: str = ""  # which description follows the comments


def read_report(body: bytes, expected: Expected) -> list[Row]:
    """The report's violations, checked against what the history says of it."""
    try:
        with pdfplumber.open(io.BytesIO(body)) as pdf:
            _expect_this_report(pdf.pages, expected)
            scored = _is_scored_form(pdf.pages[0])
            sections = _sections(pdf.pages)
            return _scored(pdf.pages[0], sections, expected) if scored else _visited(sections, expected)
    except PdfminerException as error:
        msg = "not a PDF that opens"
        raise UnreadableError(msg) from error


def _words(page: Page) -> list[Obj]:
    return list(page.extract_words(extra_attrs=["size", "non_stroking_color"]))


def _expect_this_report(pages: list[Page], expected: Expected) -> None:
    """Every page is here, each footer names this report, and page one has its date and facility."""
    header = _header(pages[0])
    if not header.get("DATE") and not header.get("FACILITY NAME"):
        raise UnreadableError(BLANK_FORM)
    for number, page in enumerate(pages, 1):
        printed = page.extract_text()
        if expected.serial not in printed or f"Page {number} of {len(pages)}" not in printed:
            msg = f"page {number} of {len(pages)} isn't this report's"
            raise UnreadableError(msg)
    if header.get("DATE") != f"{expected.day.month}/{expected.day.day}/{expected.day.year}":
        msg = f"dated {header.get('DATE')!r}, listed as {expected.day}"
        raise UnreadableError(msg)
    if header.get("FACILITY ID") != expected.place:
        msg = f"of facility {header.get('FACILITY ID')!r}, listed under {expected.place}"
        raise UnreadableError(msg)


def _header(page: Page) -> dict[str, str]:
    """The first ruled table's cells, each a label over its value."""
    tables = page.find_tables()
    if not tables:
        msg = "no header table"
        raise UnreadableError(msg)
    cells = (cell for row in tables[0].extract() for cell in row if cell)
    split = (cell.partition("\n") for cell in cells)
    return {label.strip(): " ".join(value.split()) for label, _, value in split}


def _is_scored_form(page: Page) -> bool:
    titles = {line["text"] for line in page.extract_text_lines()}
    other = titles & set(OTHER_PROGRAMS)
    if other:
        raise OtherProgramError(other.pop())
    if not titles & {SCORED_FORM, *VISIT_FORMS}:
        named = [title for title in titles if FORM_TITLE.search(title)]
        msg = f"a form we don't know: {named}"
        raise UnreadableError(msg)
    return SCORED_FORM in titles


# ---------- Sections under the bars, over as many pages as they take ----------


def _sections(pages: list[Page]) -> list[Section]:
    found: list[Section] = []
    for page in pages:
        _read_page(page, found)
    return found


def _read_page(page: Page, found: list[Section]) -> None:
    """Add this page's part of each section; what comes before its first bar belongs to the section still open."""
    top, bottom = page.find_tables()[0].bbox[3], _footer_top(page)
    bars = sorted(
        (rect for rect in page.rects if rect["fill"] and rect["width"] > BAR_WIDTH and rect["height"] > BAR_HEIGHT),
        key=lambda rect: rect["top"],
    )
    for bar in bars:
        _read_region(page, top, bar["top"], found)
        found.append(_titled(page, bar))
        top = bar["bottom"]
    _read_region(page, top, bottom, found)


def _footer_top(page: Page) -> float:
    starts = [
        word["top"] for word in _words(page) if word["x0"] < FOOTER_LEFT and FOOTER_START.match(str(word["text"]))
    ]
    if not starts:
        msg = "a page without its footer"
        raise UnreadableError(msg)
    return float(max(starts))


def _titled(page: Page, bar: Obj) -> Section:
    inside = page.crop((bar["x0"], bar["top"], bar["x1"], bar["bottom"]))
    printed = inside.filter(lambda thing: "Arial" in thing.get("fontname", "")).extract_text()  # not the icons
    parts = [part for part in printed.split() if part != "!"]
    major = parts[-1] in MAJOR if parts else False
    return Section(" ".join(parts[:-1] if major else parts), major)


def _read_region(page: Page, top: float, bottom: float, found: list[Section]) -> None:
    """The part of the open section printed between these heights: points, comments, then its description."""
    if not found or bottom - top < NEAR or found[-1].label:
        return
    section = found[-1]
    region = page.crop((0, top, page.width, bottom))
    label_top = bottom
    for line in region.extract_text_lines():
        label = next((known for known in (VIOLATION_LABEL, NOTE_LABEL) if line["text"].startswith(known)), "")
        if label and line["x0"] < LABEL_LEFT:
            section.label, label_top = label, line["top"] - NEAR
            break
    section.points += [
        int(word["text"])
        for word in _words(region)
        if word["x0"] < COMMENT_LEFT
        and word["top"] < label_top
        and word["size"] > POINTS_SIZE
        and word["non_stroking_color"] == RED
        and word["text"].isdigit()
    ]
    if label_top > top:
        said = page.crop((COMMENT_LEFT, top, page.width, label_top)).extract_text()
        section.comment += said.split()


def _items(sections: list[Section], bar: re.Pattern[str]) -> Iterator[tuple[str, str, Section]]:
    """Each section whose bar is an item's: its number, its title, and the section."""
    for section in sections:
        found = bar.match(section.title)
        if found:
            yield found[1], found[2], section


def _note(section: Section) -> str:
    said = " ".join(section.comment)
    _, label, after = said.partition(COMMENTS)
    if not label:
        msg = f"no inspector's comments under {section.title!r}"
        raise UnreadableError(msg)
    return redact(after.strip())


def _finding(code: str, title: str, section: Section) -> Row:
    return {"Code": code, "Text": title, "Note": _note(section), "Serious": section.major}


# ---------- The scored form ----------


def _scored(first: Page, sections: list[Section], expected: Expected) -> list[Row]:
    items = list(_items(sections, SCORED_BAR))
    _expect_marked_items(first, items)
    for _, _, section in items:
        if len(section.points) != 1 or not section.label:
            msg = f"{section.title!r} lacks its points or description"
            raise UnreadableError(msg)
    _expect_score(first, items, expected)
    return [_finding(code, title, section) for code, title, section in items]


def _expect_marked_items(first: Page, items: list[tuple[str, str, Section]]) -> None:
    """The items crossed on page one are the items written up.

    An item the checklist doesn't have, such as "94. REINSPECTION", takes no points and has no cross. Which column is crossed isn't compared: a report can cross "out" for an item it writes up as major.
    """
    checklist = _checklist(first)
    marked = sorted(number for number, crossed in checklist if crossed)
    listed = {number for number, _ in checklist}
    written = sorted(int(code) for code, _, found in items if int(code) in listed or found.points != [0])
    if marked != written:
        msg = f"marked {marked}, written up {written}"
        raise UnreadableError(msg)


def _checklist(page: Page) -> list[tuple[int, bool]]:
    """Each checklist row's item number, and whether it has a red cross."""
    crosses = [
        ((char["x0"] + char["x1"]) / 2, (char["top"] + char["bottom"]) / 2)
        for char in page.chars
        if char["text"] == CROSS and MARK_FONT in char["fontname"] and char["non_stroking_color"] == RED
    ]
    rows = (
        (row.bbox, cells)
        for table in page.find_tables()[1:]
        for row, cells in zip(table.rows, table.extract(), strict=True)
    )
    return [
        (int(number), any(x0 <= x <= x1 and top <= y <= bottom for x, y in crosses))
        for (x0, top, x1, bottom), cells in rows
        if (number := _numbered(cells))
    ]


def _numbered(cells: list[str | None]) -> str:
    """The item number a checklist row starts one of its cells with, or ""."""
    return next((match[1] for cell in cells if cell and (match := ITEM_NUMBER.match(cell))), "")


def _expect_score(first: Page, items: list[tuple[str, str, Section]], expected: Expected) -> None:
    """The points add up to the score printed, and that score is the history's when it gives one."""
    printed = re.search(r"SCORE\s+(\d+)", first.extract_text())
    if printed is None:
        msg = "a scored form without its score"
        raise UnreadableError(msg)
    score = int(printed[1])
    total = sum(section.points[0] for _, _, section in items)
    if FULL_SCORE - total != score:
        msg = f"score {score}, but the points add to {total}"
        raise UnreadableError(msg)
    counted = COUNTED.match(expected.score)
    if counted:
        _expect_count(len(items), int(counted[1]))
    elif float(expected.score) != score:
        msg = f"score {score}, listed as {expected.score}"
        raise UnreadableError(msg)


# ---------- The form for unscored visits ----------


def _expect_count(read: int, listed: int) -> None:
    if read != listed:
        msg = f"{read} violations read, {listed} listed"
        raise UnreadableError(msg)


def _visited(sections: list[Section], expected: Expected) -> list[Row]:
    """Items under "Violation Description" are violations; the rest are notes of what the visit was."""
    counted = COUNTED.match(expected.score)
    if not counted:
        msg = f"an unscored form for a visit listed with the score {expected.score!r}"
        raise UnreadableError(msg)
    items = list(_items(sections, VISIT_BAR))
    if any(not section.label for _, _, section in items):
        msg = "an item without its description"
        raise UnreadableError(msg)
    cited = [(code, title, section) for code, title, section in items if section.label == VIOLATION_LABEL]
    _expect_count(len(cited), int(counted[1]))
    return [_finding(code, title, section) for code, title, section in cited]
