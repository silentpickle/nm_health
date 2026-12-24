# Copyright (c) 2026 nm_health contributors
"""Read one Fresno County food inspection report (a Crystal Reports PDF with no tags).

It goes by what the page prints and where: an item's number at the left margin, then bold "Violation:", "Comments:"
and "Remedy:" under it, up to the temperature table. A report that doesn't hold together raises `UnreadableError`:
a line that fits nowhere, an item without its violation and remedy, or one also listed as in compliance. The stamp
"FACILITY CLOSED" is the only result the form states. Names of people are taken out of the inspector's comments.
"""

import io
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.utils.exceptions import PdfminerException

from nm_health.agencies.collect import Row
from nm_health.viewmodel import redact

FORM_TITLE = "Official Consumer Food Protection Inspection Report"
VIOLATIONS_HEADING = "Violations / Not in compliance"
COMPLIANCE_HEADING = "Observed and in Compliance:"
END_HEADINGS = ("TEMPERATURE CONTROL:", COMPLIANCE_HEADING, "General Comments:")
VIOLATION, COMMENTS, REMEDY = "Violation:", "Comments:", "Remedy:"
LABEL_LEFT = 50  # item numbers and titles start left of this, labels and their words right of it
RED = (1.0, 0.0, 0.0)
ITEM = re.compile(r"^(\d{1,2}[a-z]?)\.\s+(.+)$")
FOOTER = re.compile(r"Page (\d+) of (\d+)$")
FACILITY = re.compile(r"FACILITY ID:\s*(FA\d+)")
TIME_IN = re.compile(r"Time In:\s*(\d\d/\d\d/\d{4})")
FILLER = frozenset({".", "-"})  # the template leaves these around the comments
MOST_DAYS_EARLIER = 14  # the site lists some reports a day or more after the visit they describe
LEAST_NAME = 5  # shorter than this isn't a person's full name
NAMED = "[name]"
# Where the report prints a person's or an owner's name.
NAMES = (
    re.compile(r"Received By:[ \t]*([^,\n]*?)[ \t]*(?:,|Inspected By:|$)", re.MULTILINE),
    re.compile(r"Inspected By:[ \t]*(.+)$", re.MULTILINE),
    re.compile(r"FSC Name:[ \t]*(.*?)[ \t]*Exp\. Date:"),
    re.compile(r"^[A-Z .'-]+ CA \d{5}.*\n[ \t]*([^\n(]+)", re.MULTILINE),
)


class UnreadableError(Exception):
    """The report can't be read with certainty; the message says why."""


@dataclass(frozen=True)
class Line:
    """One printed line."""

    left: float
    bold: bool
    text: str


@dataclass
class Item:
    """One violation as it is printed."""

    code: str
    title: str
    parts: dict[str, list[str]] = field(default_factory=dict)
    last: str = ""  # the label the next line continues


def read_report(body: bytes, place: str, listed: date) -> Row:
    """The visit's date, its violations, and whether it is stamped closed, checked against what the site listed."""
    try:
        with pdfplumber.open(io.BytesIO(body)) as pdf:
            closed = _stamped(pdf.pages[0])
            lines = list(_lines(pdf.pages))
            printed = "\n".join(page.extract_text() for page in pdf.pages)
    except PdfminerException as error:
        msg = "not a PDF that opens"
        raise UnreadableError(msg) from error
    day = _expect_this_report(lines, place, listed)
    items = _items(lines)
    _expect_whole(items, _in_compliance(lines))
    names = _names(printed)
    findings = [{"Code": item.code, "Text": item.title, "Note": _note(item, names)} for item in items]
    return {"Date": day.isoformat(), "Closed": closed, "Findings": findings}


def _lines(pages: list[Page]) -> Iterator[Line]:
    """Every page's lines but its footer, which must number the pages."""
    for number, page in enumerate(pages, 1):
        found = page.extract_text_lines(return_chars=True)
        _expect_numbered(found, number, len(pages))
        for line in (line for line in found if not FOOTER.search(line["text"])):
            yield Line(line["x0"], "Bold" in line["chars"][0]["fontname"], line["text"])


def _expect_numbered(found: list[Row], number: int, pages: int) -> None:
    footers = [match for line in found if (match := FOOTER.search(line["text"]))]
    if not footers or (int(footers[-1][1]), int(footers[-1][2])) != (number, pages):
        msg = f"page {number} of {pages} isn't numbered so"
        raise UnreadableError(msg)


def _stamped(page: Page) -> bool:
    """Whether page one bears the red stamp "FACILITY CLOSED"."""
    red = {word["text"] for word in page.extract_words(extra_attrs=["non_stroking_color"]) if _is_red(word)}
    return {"FACILITY", "CLOSED"} <= red


def _is_red(word: Row) -> bool:
    return bool(word["non_stroking_color"] == RED)


def _expect_this_report(lines: list[Line], place: str, listed: date) -> date:
    """The day of the visit, from a report of this place dated on or shortly before the day listed."""
    printed = "\n".join(line.text for line in lines)
    if FORM_TITLE not in printed:
        msg = "a form we don't know"
        raise UnreadableError(msg)
    facility, time_in = FACILITY.search(printed), TIME_IN.search(printed)
    if facility is None or facility[1] != place:
        msg = f"not the report of facility {place}"
        raise UnreadableError(msg)
    if time_in is None:
        msg = "a report without its date"
        raise UnreadableError(msg)
    day = datetime.strptime(time_in[1], "%m/%d/%Y").date()  # noqa: DTZ007 - a calendar day, no time zone
    if not 0 <= (listed - day).days <= MOST_DAYS_EARLIER:
        msg = f"dated {day}, listed as {listed}"
        raise UnreadableError(msg)
    return day


def _section(lines: list[Line], heading: str) -> list[Line]:
    """The lines under a bold heading, up to the next heading that ends a section."""
    starts = [number for number, line in enumerate(lines) if line.bold and line.text.startswith(heading)]
    if not starts:
        return []
    found = lines[starts[0] + 1 :]
    ends = (number for number, line in enumerate(found) if line.bold and line.text.startswith(END_HEADINGS))
    return found[: next(ends, len(found))]


def _items(lines: list[Line]) -> list[Item]:
    if not any(line.bold and line.text.startswith(VIOLATIONS_HEADING) for line in lines):
        msg = "no list of violations"
        raise UnreadableError(msg)
    items: list[Item] = []
    for line in _section(lines, VIOLATIONS_HEADING):
        if line.left < LABEL_LEFT:
            _start_or_wrap(items, line)
        else:
            _continue(items, line)
    return items


def _start_or_wrap(items: list[Item], line: Line) -> None:
    """A numbered line at the margin starts an item; another one there ends its title."""
    found = ITEM.match(line.text)
    if found:
        items.append(Item(found[1], found[2]))
    elif items and not items[-1].parts:
        items[-1].title += f" {line.text}"
    else:
        msg = f"a line that fits no violation: {line.text[:40]!r}"
        raise UnreadableError(msg)


def _continue(items: list[Item], line: Line) -> None:
    """A labelled line opens a part of the item; any other line goes on with the part that is open."""
    label = next((known for known in (VIOLATION, COMMENTS, REMEDY) if line.bold and line.text.startswith(known)), "")
    if not items or not (label or items[-1].last):
        msg = f"words before any violation: {line.text[:40]!r}"
        raise UnreadableError(msg)
    item = items[-1]
    if label in item.parts:
        msg = f"item {item.code} has two of {label}"
        raise UnreadableError(msg)
    item.last = label or item.last
    item.parts.setdefault(item.last, []).append(line.text.removeprefix(label).strip())


def _in_compliance(lines: list[Line]) -> set[str]:
    return {found[1] for line in _section(lines, COMPLIANCE_HEADING) if (found := ITEM.match(line.text))}


def _expect_whole(items: list[Item], in_compliance: set[str]) -> None:
    codes = [item.code for item in items]
    if len(set(codes)) != len(codes) or set(codes) & in_compliance:
        msg = "an item listed twice"
        raise UnreadableError(msg)
    for item in items:
        if not {VIOLATION, REMEDY} <= item.parts.keys():
            msg = f"item {item.code} lacks its violation or remedy"
            raise UnreadableError(msg)


def _names(printed: str) -> list[str]:
    found = (match[1].strip() for pattern in NAMES for match in pattern.finditer(printed))
    return [name for name in found if len(name) >= LEAST_NAME]


def _note(item: Item, names: list[str]) -> str:
    """The inspector's comments, without the template's filler, phones, emails or the names the report gives."""
    lines = [line for line in item.parts.get(COMMENTS, []) if line not in FILLER]
    said = " ".join(lines).removeprefix(".").removeprefix("- ").strip()
    for name in names:
        said = re.sub(re.escape(name), NAMED, said, flags=re.IGNORECASE)
    return redact(said)
