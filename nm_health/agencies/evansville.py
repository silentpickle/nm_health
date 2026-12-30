# Copyright (c) 2026 nm_health contributors
"""Vanderburgh County, Indiana (Evansville): the county's two weekly PDFs of restaurant inspections.

One lists inspections with their dates and counts, the other the violations with no date. They are joined by week and
place. Violations whose inspection the dated list leaves out can't be dated, so they are counted and not shown; a week
that dates only its clean inspections is left out whole, since showing those alone would mislead.
The PDFs are read by their ruled tables (docs/pdf-reading.md). One odd row is left out; a PDF that doesn't agree
with itself is set aside whole.
"""

import io
import re
import sys
from calendar import month_name
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pdfplumber
from pdfplumber.page import Page as PdfPage
from pdfplumber.table import Table
from pdfplumber.utils.exceptions import PdfminerException

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, slugged, text
from nm_health.agencies.forms import Page, words
from nm_health.agencies.record import Agency, Finding, Visit, always
from nm_health.statuses import NO_GRADE, status_table

LIST_URL = "https://vanderburghhealth.org/food-inspection-report/"
PAUSE_SECONDS = 2.0
FILES = "report"
REPORT_LINKS = "//a[substring(@href, string-length(@href) - 3) = '.pdf'][contains(., 'Violations')]"
# Each PDF says which week it covers: Inspection Date between '11/29/2026 and 12/05/2026'.
PERIOD = re.compile(r"Inspection Date between '(\d\d/\d\d/\d{4}) and (\d\d/\d\d/\d{4})'")
LONG_DATE = re.compile(r"(?P<month>[A-Z][a-z]+) (?P<day>\d{1,2}), (?P<year>\d{4})")
MONTHS = tuple(month_name[1:])
INSPECTIONS, VIOLATIONS = "inspections", "violations"
NAMES = ("(Facility) Facility Name", "(Facility) Address")
COLUMNS = {
    INSPECTIONS: (*NAMES, "Inspection Date", "Number of Violations", "Comments"),
    VIOLATIONS: (*NAMES, "Violation Type", "Observation", "Comments"),
}
MARK = 2  # the column that holds a row's date, or its violation's type
MOST_UNREAD = 0.25  # of a PDF's rows; past this it is a new layout, not an odd row
UNTYPED = "Violation of no stated type"
EDGE = 1.0  # points a word may stick out of its column
# The county's page defines P, Pf and Core; its reports also print C and the older words.
TYPES = {
    "p": "Priority item",
    "pf": "Priority foundation item",
    "c": "Core item",
    "core": "Core item",
    "critical": "Critical",
    "non-critical": "Non-critical",
}
SERIOUS = ("p", "critical")
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})
Key = tuple[str, str]
Period = tuple[str, str]


@dataclass
class Sheet:
    """What one page's table gives."""

    kind: str = ""
    rows: list[list[str]] = field(default_factory=list)
    stray: int = 0  # lines with something in a column and no place
    marks: int = 0  # dates or types printed in their column, counted apart from the table


def fetch(saver: Saver, _since: date) -> None:
    """Save the rows of every report the county lists; its list goes back to July 2026."""
    session = forms.Session(replace(saver, pause_seconds=PAUSE_SECONDS), saver.user_agent, Page)
    urls = _listed(session.ask(LIST_URL))
    set_aside = sum(not _report(saver, session, url) for url in urls)
    sys.stderr.write(f"evansville: {set_aside} of {len(urls)} report(s) set aside\n")


def _listed(page: Page) -> list[str]:
    links = page.tree.xpath(REPORT_LINKS)
    urls = [link.get("href").replace("http://", "https://") for link in links]
    kinds = {words(link).endswith("No Violations") for link in links}
    if kinds != {True, False}:
        msg = f"{LIST_URL}: not the list of both reports"
        raise SourceError(msg)
    return list(dict.fromkeys(urls))


def _report(saver: Saver, session: forms.Session[Page], url: str) -> bool:
    """Save one PDF's rows. A PDF that doesn't check out is named, not saved, and asked for again next time."""
    name = f"{FILES}-{slugged(*urlsplit(url).path.split('/')[-3:])}.json"
    if saver.reuse(url, name) is not None:
        return True
    rows, problem = _rows(session.ask(url).body)
    if problem:
        sys.stderr.write(f"evansville: {url} set aside: {problem}\n")
        return False
    forms.once(saver, name, url, lambda: [{**row, "Url": url} for row in rows])
    return True


def _rows(body: bytes) -> tuple[list[Row], str]:
    """The PDF's rows, or why it can't be trusted."""
    try:
        with pdfplumber.open(io.BytesIO(body)) as pdf:
            stated = PERIOD.search(pdf.pages[0].extract_text())
            sheets = [_sheet(page) for page in pdf.pages]
    except PdfminerException as error:
        return [], f"not a readable PDF ({error})"
    if not stated:
        return [], "it doesn't say which week it covers"
    problem = _sheets_problem(sheets)
    if problem:
        return [], problem
    start, end = (_slashed(day) for day in stated.groups())
    kind = _kind(sheets)
    lines = [cells for sheet in sheets for cells in sheet.rows]
    rows = [(cells, _row(kind, start, end, cells)) for cells in lines]
    unread = [cells for cells, row in rows if row is None]
    if len(unread) > len(lines) * MOST_UNREAD:
        return [], f"{len(unread)} of {len(lines)} row(s) can't be read"
    for cells in unread:
        sys.stderr.write(f"evansville: {kind} from {start}: {cells[0]}'s row can't be read; left out\n")
    return [row for _, row in rows if row], ""


def _kind(sheets: list[Sheet]) -> str:
    """Which of the two reports this is; "" when its pages don't say, or disagree."""
    kinds = {sheet.kind for sheet in sheets if sheet.kind}
    return kinds.pop() if len(kinds) == 1 else ""


def _sheets_problem(sheets: list[Sheet]) -> str:
    if not _kind(sheets):
        return "it has no table with the expected columns"
    if any(sheet.stray for sheet in sheets):
        return "a line has no place to belong to"
    found = sum(bool(cells[MARK]) for sheet in sheets for cells in sheet.rows)
    marks = sum(sheet.marks for sheet in sheets)
    if found != marks:
        return f"its table holds {found} row(s) and its column prints {marks}"
    return "" if found else "no rows"


def _flat(cell: str | None) -> str:
    return " ".join((cell or "").split())


def _sheet(page: PdfPage) -> Sheet:
    """The page's table, found by its column titles. A page without them may hold single lines only."""
    stray = 0
    for table in page.find_tables():
        printed = [[_flat(cell) for cell in row] for row in table.extract()]
        number, kind = _titles(printed)
        if kind:
            return _below(page, table, printed, number, kind)
        stray += sum(sum(map(bool, cells)) > 1 for cells in printed)
    return Sheet(stray=stray)


def _titles(printed: list[list[str]]) -> tuple[int, str]:
    """Which row holds a report's column titles, and whose; -1 and "" when none does."""
    found = (
        (number, kind)
        for number, cells in enumerate(printed)
        for kind, titles in COLUMNS.items()
        if set(titles) <= set(cells)
    )
    return next(found, (-1, ""))


def _below(page: PdfPage, table: Table, printed: list[list[str]], header: int, kind: str) -> Sheet:
    """The rows under the column titles."""
    places = [printed[header].index(title) for title in COLUMNS[kind]]
    sheet = Sheet(kind)
    for cells in printed[header + 1 :]:
        picked = [cells[place] for place in places]
        if picked[0] and picked[1]:
            sheet.rows.append(picked)
        elif any(picked[1:]):
            sheet.stray += 1
    title = table.rows[header].cells[places[MARK]]
    sheet.marks = _marks(page, title, kind, sheet.rows) if title else 0
    return sheet


def _marks(page: PdfPage, title: tuple[float, float, float, float], kind: str, rows: list[list[str]]) -> int:
    """How many dates or violation types the page prints under that column title."""
    left, _, right, bottom = title
    expected = set(MONTHS) if kind == INSPECTIONS else {*TYPES, *(row[MARK].casefold() for row in rows)}
    wanted = {word.casefold() for word in expected}
    return sum(
        word["text"].casefold() in wanted
        for word in page.extract_words()
        if word["x0"] >= left - EDGE and word["x1"] <= right + EDGE and word["top"] >= bottom - EDGE
    )


def _slashed(day: str) -> str:
    month, dom, year = (int(part) for part in day.split("/"))
    return date(year, month, dom).isoformat()


def _long(day: str) -> str:
    """'December 4, 2026' -> '2026-12-04'; "" when it is no date."""
    found = LONG_DATE.fullmatch(day)
    if not found or found["month"] not in MONTHS:
        return ""
    return date(int(found["year"]), MONTHS.index(found["month"]) + 1, int(found["day"])).isoformat()


def _row(kind: str, start: str, end: str, cells: list[str]) -> Row | None:
    """One line of a report; None when its date, count or type can't be read."""
    name, address, mark, value, _comments = cells
    row = {"Kind": kind, "From": start, "To": end, "Name": name, "Address": address}
    if kind == VIOLATIONS:
        return row | {"Type": mark, "Observation": value} if mark or value else None
    day = _long(mark)
    if not (start <= day <= end and value.isdigit()):
        return None
    return row | {"Date": day, "Violations": value}


def _key(row: Row) -> Key:
    return text(row, "Name").casefold(), text(row, "Address").casefold()


def _weeks(folder: Path) -> dict[Period, dict[str, list[Row]]]:
    weeks: dict[Period, dict[str, list[Row]]] = {}
    for row in saved_rows(folder, FILES):
        week = weeks.setdefault((row["From"], row["To"]), {INSPECTIONS: [], VIOLATIONS: []})
        week[row["Kind"]].append(row)
    return weeks


def read(folder: Path) -> Iterator[Visit]:
    """One visit per dated inspection whose violations are all accounted for."""
    left: Counter[str] = Counter()
    ids: Counter[str] = Counter()
    for _, week in sorted(_weeks(folder).items()):
        for visit in _week(week, left):
            ids[visit.id] += 1
            yield visit if ids[visit.id] == 1 else replace(visit, id=f"{visit.id}/{ids[visit.id]}")
    sys.stderr.write(
        f"evansville: left out {left['weeks']} week(s) without dated violations, "
        f"{left['undated']} other inspection(s) with violations and no date, and "
        f"{left['unmatched']} dated one(s) whose violations don't match their count\n"
    )


def _week(week: dict[str, list[Row]], left: Counter[str]) -> Iterator[Visit]:
    cited: dict[Key, list[Row]] = {}
    for row in week[VIOLATIONS]:
        cited.setdefault(_key(row), []).append(row)
    inspections = list({tuple(sorted(row.items())): row for row in week[INSPECTIONS]}.values())
    dated = Counter(_key(row) for row in inspections if int(row["Violations"]))
    if not (cited and dated):  # shown alone, the week's clean inspections would hide the others
        left["weeks"] += 1
        return
    left["undated"] += len(cited.keys() - dated.keys())
    for row in inspections:
        count = int(row["Violations"])
        found = cited.get(_key(row), []) if count else []
        if count and (dated[_key(row)] > 1 or len(found) != count):
            left["unmatched"] += 1
            continue
        yield _visit(row, found)


def _visit(row: Row, cited: list[Row]) -> Visit:
    name, address = text(row, "Name"), text(row, "Address")
    place = slugged(name, address)
    return Visit(
        id=f"{place}/{row['Date']}",
        place_id=place,
        name=name,
        address=address,
        date=row["Date"],
        result=NO_RESULT,
        link=text(row, "Url"),
        findings=tuple(_finding(line) for line in cited),
    )


def _finding(row: Row) -> Finding:
    code = text(row, "Type")
    return Finding(
        text=TYPES.get(code.casefold(), code) or UNTYPED,
        code=code,
        note=text(row, "Observation"),
        serious=code.casefold() in SERIOUS,
    )


AGENCY = Agency(
    id="evansville",
    name="Vanderburgh County Health Department",
    area="Restaurants in Vanderburgh County (Evansville), Indiana, since September 2026",
    state="IN",
    page_url=LIST_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    rolls_off=always,
    caution=(
        "The county gives no overall result. Until September 2026 it didn't say when the inspections that found "
        "violations were made, so those weeks are left out, clean inspections included."
    ),
)
