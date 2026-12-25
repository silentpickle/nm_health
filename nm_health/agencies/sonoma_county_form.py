# Copyright (c) 2026 nm_health contributors
"""Read one Sonoma County food inspection report: typed answers over a picture of a form.

Three layouts: the permanent facility's checklist, the mobile facility's checklist, and the short follow-up form.
Ticks are small pictures placed on the form. A report that can't be read with certainty raises or is set aside.
The permit holder, inspector and staff named on the form are not read.
"""

import io
import re
from datetime import date
from typing import Any, NamedTuple

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from nm_health.agencies.collect import Row
from nm_health.viewmodel import redact

GREEN, YELLOW, RED = "GREEN - Pass", "YELLOW - Conditional Pass", "RED - Closed"
NOT_APPLICABLE, NO_RESULT = "Placard not applicable at this time", "No overall result given"
PERMANENT, MOBILE, SHORT = "permanent", "mobile", "short"

Box = tuple[float, float]  # left, top


class Layout(NamedTuple):
    """Where a form puts its typed answers, as (top, left, right)."""

    record: Box
    day: tuple[int, int, int]
    name: tuple[int, int, int]
    body: tuple[int, int]  # top and bottom of the text on the pages after the first


LAYOUTS = {
    PERMANENT: Layout((577, 218), (218, 940, 1275), (218, 0, 560), (300, 1600)),
    MOBILE: Layout((597, 258), (212, 1040, 1275), (212, 0, 360), (300, 1550)),
    SHORT: Layout((46, 372), (321, 960, 1275), (230, 140, 720), (600, 1450)),  # every page is signed
}
PLACARD_ADDRESS, PLACARD_CITY = (265, 0, 560), (265, 560, 940)
SHORT_ADDRESS, SHORT_CITY, SHORT_ZIP = (260, 100, 560), (260, 560, 800), (260, 840, 1040)
SHORT_RESULT = (490, 0, 250)
NEAR = 6  # how far a typed word may sit from its place
RECORD = re.compile(r"PR\d{7}")
US_DATE = re.compile(r"(\d\d)/(\d\d)/(\d{4})")
FIVE_DIGITS = re.compile(r"\d{5}")
CITY_ZIP = re.compile(r"(.*?), CA (\d{5})(?:-\d{4})?")
LABEL_SIZE = 14  # the bold text of this size repeats the pictured form's labels, garbled

SIGNATURES_TOP = 1450  # on the first page
SUSPENSION = "NOTICE OF TEMPORARY SUSPENSION"

PLACARD_TOP, PLACARD_BOXES = (1370, 1410), {145: GREEN, 376: YELLOW, 714: RED, 1035: NOT_APPLICABLE}
BOX_SIZE, BOX_SLACK = 18, 15
TICK_WIDTH, TICK_HEIGHT = (20, 42), (12, 28)
TITLE_LINES = 3

# The permanent checklist's critical items: (top of the row's tick, code), and each column's left edge.
LEFT_ROWS = dict(zip(
    (523, 541, 560, 599, 617, 636, 674, 693, 713, 750, 769, 787, 806, 824, 864),
    ("1a", "1b", "1c", "2", "3", "4", "5a", "5b", "6", "7", "8", "9", "10", "11", "12"), strict=True,
))  # fmt: skip
RIGHT_ROWS = dict(zip(
    (524, 543, 561, 600, 619, 636, 674, 712, 750, 788, 826, 864),
    ("13", "14a", "14b", "15", "16", "17", "18", "19", "20", "21", "22", "23"), strict=True,
))  # fmt: skip
CRITICAL_COLUMNS = {526: (LEFT_ROWS, "MAJ"), 563: (LEFT_ROWS, "MIN"),
                    1140: (RIGHT_ROWS, "MAJ"), 1176: (RIGHT_ROWS, "MIN")}  # fmt: skip
CRITICAL_TOPS = (510, 885)
# The other items: three columns of rows one pitch apart; gaps are the headings.
GOOD_TOPS, GOOD_FIRST, GOOD_PITCH = (945, 1215), 954, 16.75
GOOD_COLUMNS = {
    379: {0: "24", 2: "25", 4: "26", 5: "27", 6: "28", 7: "29", 9: "30a", 10: "30b", 11: "30c", 12: "31a",
          13: "31b", 14: "32a"},
    782: {0: "32b", 2: "33", 3: "34", 4: "35", 5: "36", 6: "37", 7: "38", 8: "39", 9: "40", 11: "41", 12: "42",
          13: "43", 14: "44a"},
    1193: {0: "44b", 1: "44c", 2: "44d", 3: "44e", 5: "45", 6: "46", 8: "47a", 9: "47b", 10: "47c", 12: "48",
           13: "49", 14: "50"},
}  # fmt: skip
COLUMN_SLACK = 14
ROW_SLACK = 7
# The mobile checklist's columns of ticks: left edges, and the rows' tops.
MOBILE_COLUMNS = {"MAJ": ((560, 595),), "MIN": ((596, 630), (1180, 1215))}
MOBILE_TOPS = (400, 1450)

ITEM = re.compile(r"(\d{1,2}[a-z]?)\.\s+(\S.*)")
SEVERITY = re.compile(r"Status:\s*(MAJ|MIN)")
FLAGS = {"Corrected On Site": "Corrected on site.", "Repeat": "Repeat violation."}
COMMENTS = "Inspector Comments:"
AFTER_COMMENTS = re.compile(r"Violation Code ?[-:]|Correct By Date")  # may follow on the same line


class UnreadableError(Exception):
    """The report can't be read with certainty; the message says why."""


class Sheet(NamedTuple):
    """One page's typed words and lines, and the pictures on it."""

    words: list[Row]
    lines: list[tuple[float, str]]
    pictures: list[Row]


def read_report(body: bytes, permit: str) -> Row:
    """The report's date, placard and findings; "SetAside" says why the findings are missing."""
    sheets = _sheets(body)
    layout = _layout(sheets[0], permit)
    result = _result(layout, sheets[0])
    if result != RED and any(SUSPENSION in line for sheet in sheets for _, line in sheet.lines):
        msg = f"a notice of suspension, but the result reads {result!r}"
        raise UnreadableError(msg)
    read: Row = {"Date": _day(layout, sheets[0]), "Result": result, **_header(layout, sheets[0])}
    try:
        findings = _findings(layout, sheets)
        _cross_check(layout, sheets[0], findings)
    except UnreadableError as error:
        return {**read, "SetAside": str(error)}
    return {**read, "Findings": findings}


def _typed(found: dict[str, Any]) -> bool:
    label = found["object_type"] == "char" and found["fontname"].endswith("Bold") and round(found["size"]) == LABEL_SIZE
    return not label


def _sheets(body: bytes) -> list[Sheet]:
    try:
        with pdfplumber.open(io.BytesIO(body)) as pdf:
            return [_sheet(page) for page in pdf.pages]
    except PdfminerException as error:
        msg = "not a PDF that opens"
        raise UnreadableError(msg) from error


def _sheet(page: Page) -> Sheet:
    typed = page.filter(_typed)
    lines = [(line["top"], " ".join(line["text"].split())) for line in typed.extract_text_lines()]
    return Sheet(typed.extract_words(), lines, page.images)


def _field(sheet: Sheet, at: tuple[int, int, int]) -> str:
    top, left, right = at
    found = [w for w in sheet.words if abs(w["top"] - top) <= NEAR and left <= w["x0"] < right]
    return " ".join(w["text"] for w in sorted(found, key=lambda w: w["x0"]))


def _layout(sheet: Sheet, permit: str) -> str:
    """Which form it is, told by where its record number stands; the number must be the listed one."""
    if not sheet.words:
        msg = "no text layer"
        raise UnreadableError(msg)
    records = [w for w in sheet.words if RECORD.fullmatch(w["text"])]
    found = [(name, word["text"]) for word in records for name, layout in LAYOUTS.items() if _at(word, layout.record)]
    if not found:
        msg = "not one of the county's inspection forms"
        raise UnreadableError(msg)
    name, printed = found[0]
    if printed != permit:
        msg = f"the report is of {printed}, listed as {permit}"
        raise UnreadableError(msg)
    return name


def _at(word: Row, box: Box) -> bool:
    left, top = box
    return bool(abs(word["x0"] - left) <= NEAR and abs(word["top"] - top) <= NEAR)


def _day(layout: str, sheet: Sheet) -> str:
    printed = _field(sheet, LAYOUTS[layout].day)
    found = US_DATE.fullmatch(printed)
    if found is None:
        msg = f"the date reads {printed!r}"
        raise UnreadableError(msg)
    return date(int(found[3]), int(found[1]), int(found[2])).isoformat()


def _result(layout: str, sheet: Sheet) -> str:
    if layout == MOBILE:
        return NO_RESULT
    return _placard(sheet) if layout == PERMANENT else _written_result(sheet)


def _placard(sheet: Sheet) -> str:
    """The one ticked placard box; none ticked is no result."""
    low, high = PLACARD_TOP
    ticks = [p["x0"] for p in sheet.pictures
             if low <= p["top"] <= high and p["width"] <= BOX_SIZE and p["height"] <= BOX_SIZE]  # fmt: skip
    if not ticks:
        return NO_RESULT
    found = [word for x0 in ticks for left, word in PLACARD_BOXES.items() if abs(x0 - left) <= BOX_SLACK]
    if len(ticks) != 1 or len(found) != 1:
        msg = f"{len(ticks)} placard ticks, {len(found)} in a box"
        raise UnreadableError(msg)
    return found[0]


def _written_result(sheet: Sheet) -> str:
    """The short form types its result in words."""
    printed = _field(sheet, SHORT_RESULT).replace(" ", "")
    if not printed:
        return NO_RESULT
    for word in (GREEN, YELLOW, RED, NOT_APPLICABLE):
        first = word.split()[0]
        if printed.startswith((first, first.upper())):
            return word
    msg = f"the result reads {printed!r}"
    raise UnreadableError(msg)


def _header(layout: str, sheet: Sheet) -> Row:
    """Name, address, city and ZIP; the mobile form's address is where it was inspected, so it is not taken."""
    found = {"Name": _field(sheet, LAYOUTS[layout].name), "Address": "", "City": "", "Zip": ""}
    if layout == PERMANENT:
        found["Address"] = _field(sheet, PLACARD_ADDRESS)
        parts = CITY_ZIP.fullmatch(_field(sheet, PLACARD_CITY))
        if parts:
            found |= {"City": parts[1], "Zip": parts[2]}
    if layout == SHORT:
        found["Address"] = _field(sheet, SHORT_ADDRESS)
        found["City"] = _field(sheet, SHORT_CITY)
        zipped = FIVE_DIGITS.search(_field(sheet, SHORT_ZIP))
        found["Zip"] = zipped[0] if zipped else ""
    return found


def _observed(layout: str, sheets: list[Sheet]) -> list[str]:
    """The typed lines after "Observations:", across the pages."""
    low, high = LAYOUTS[layout].body
    lines = [line for top, line in sheets[0].lines if top < SIGNATURES_TOP]
    lines += [line for sheet in sheets[1:] for top, line in sheet.lines if low < top < high]
    if "Observations:" not in lines:
        msg = "no Observations heading"
        raise UnreadableError(msg)
    return lines[lines.index("Observations:") + 1 :]


def _findings(layout: str, sheets: list[Sheet]) -> list[Row]:
    lines = _observed(layout, sheets)
    statuses = [at for at, line in enumerate(lines) if line.startswith("Status:")]
    starts = [_title_start(lines, at) for at in statuses]
    ends = [*starts, len(lines)][1:]
    return [
        _finding(layout, " ".join(lines[start:at]), lines[at:end])
        for start, at, end in zip(starts, statuses, ends, strict=True)
    ]


def _title_start(lines: list[str], status: int) -> int:
    """Where the numbered title above a status begins; a long one wraps."""
    for at in range(status - 1, max(status - TITLE_LINES, 0) - 1, -1):
        if ITEM.fullmatch(lines[at]):
            return at
    msg = "a status without its numbered item"
    raise UnreadableError(msg)


def _finding(layout: str, heading: str, block: list[str]) -> Row:
    """One item: its title, severity, flags and the inspector's comments; the law's text is left out."""
    code, title = heading.split(".", 1)
    severity = SEVERITY.fullmatch(block[0])
    if severity is None:
        msg = f"item {code} reads {block[0]!r}"
        raise UnreadableError(msg)
    said, flags = _comments(layout, code, block[1:])
    note = redact(" ".join([said, *flags]).strip())
    return {"Code": code, "Text": title.strip(), "Note": note, "Serious": severity[1] == "MAJ"}


def _comments(layout: str, code: str, block: list[str]) -> tuple[str, list[str]]:
    """What the inspector wrote, up to the law's text; the mobile form may leave that out."""
    flags = [flag for line in block if line.startswith("Type:") for word, flag in FLAGS.items() if word in line]
    at = next((n for n, line in enumerate(block) if line.startswith(COMMENTS)), None)
    if at is None:
        return "", flags
    said = " ".join([block[at].removeprefix(COMMENTS), *block[at + 1 :]])
    written, *after = AFTER_COMMENTS.split(said, maxsplit=1)
    if not after and layout != MOBILE:
        msg = f"item {code}: no end to the inspector's comments"
        raise UnreadableError(msg)
    return " ".join(written.split()), flags


def _ticks(sheet: Sheet, tops: tuple[int, int]) -> list[Box]:
    return [
        (p["x0"], p["top"]) for p in sheet.pictures
        if tops[0] <= p["top"] <= tops[1]
        and TICK_WIDTH[0] <= p["width"] <= TICK_WIDTH[1] and TICK_HEIGHT[0] <= p["height"] <= TICK_HEIGHT[1]
    ]  # fmt: skip


def _critical_marks(sheet: Sheet) -> set[tuple[str, str]]:
    return {
        (_row(rows, top), severity)
        for x0, top in _ticks(sheet, CRITICAL_TOPS)
        for left, (rows, severity) in CRITICAL_COLUMNS.items()
        if abs(x0 - left) <= COLUMN_SLACK
    }


def _row(rows: dict[int, str], top: float) -> str:
    nearest = min(rows, key=lambda row: abs(row - top))
    if abs(nearest - top) > ROW_SLACK:
        msg = "a tick between the checklist's rows"
        raise UnreadableError(msg)
    return rows[nearest]


def _good_marks(sheet: Sheet) -> set[tuple[str, str]]:
    return {
        (_good_code(codes, top), "MIN")
        for x0, top in _ticks(sheet, GOOD_TOPS)
        for left, codes in GOOD_COLUMNS.items()
        if abs(x0 - left) <= COLUMN_SLACK
    }


def _good_code(codes: dict[int, str], top: float) -> str:
    code = codes.get(round((top - GOOD_FIRST) / GOOD_PITCH))
    if code is None:
        msg = "a tick beside a heading"
        raise UnreadableError(msg)
    return code


def _worst(findings: list[Row]) -> dict[str, str]:
    """Each cited item once, as MAJ if any of its entries is: the checklist has one tick an item."""
    major = {f["Code"] for f in findings if f["Serious"]}
    return {f["Code"]: "MAJ" if f["Code"] in major else "MIN" for f in findings}


def _cross_check(layout: str, sheet: Sheet, findings: list[Row]) -> None:
    """The typed observations must agree with page 1's ticks; the short form has none."""
    typed = _worst(findings)
    if layout == PERMANENT:
        ticked = _critical_marks(sheet) | _good_marks(sheet)
        if ticked != set(typed.items()):
            msg = f"ticked {sorted(ticked)}, but typed {sorted(typed.items())}"
            raise UnreadableError(msg)
    if layout == MOBILE:
        _expect_counts(sheet, list(typed.values()))


def _expect_counts(sheet: Sheet, typed: list[str]) -> None:
    """The mobile checklist is checked by how many MAJ and MIN ticks it has."""
    ticks = _ticks(sheet, MOBILE_TOPS)
    for severity, spans in MOBILE_COLUMNS.items():
        ticked = sum(low <= x0 <= high for x0, _ in ticks for low, high in spans)
        if ticked != typed.count(severity):
            msg = f"{ticked} {severity} ticks, but {typed.count(severity)} items typed"
            raise UnreadableError(msg)
