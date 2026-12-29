# Copyright (c) 2026 nm_health contributors
"""Maricopa County (Phoenix): every permit found by zip code and name, then each permit's page and needed reports.

The county's list shows no last inspection or change, so a permit's page is asked again only when its turn comes round.
"""

import json
import re
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import MOST_FAILED, Row, Saver, SourceError, saved_rows, text, us_day
from nm_health.agencies.forms import Page, WrongPageError, lines, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, NO_GRADE, Doors, Meaning, State, status_table
from nm_health.viewmodel import redact

SILENT = "silent"  # in the name of a saved report that counts priority violations and describes none
MOST_SILENT_SHARE = 0.01  # the county leaves a few out; more would be our mistake
SITE = "https://envapp.maricopa.gov"
SEARCH_PAGE = f"{SITE}/EnvironmentalHealth/FoodInspections"
PLACES, PERMITS, REPORTS = "places", "permit", "report"
ZIPS = range(85001, 85400)  # the county's zip codes all fall in here, PO boxes and shared ones too
NAME_PARTS = "aeiou"  # a name search matches any part of a name: these find the places that have no zip code
ROUND_LIMIT = 1000  # a list of an exact number of thousands looks cut off
LIST_DAYS = 7  # how long a search's answer is kept
PERMIT_DAYS = 30  # how long a permit's page is kept
PAUSE_SECONDS = 2.0  # between requests
FOOD_TYPES = ("Food Establishment - ", "Mobile Food Annual - ")
LISTED = ("permitId", "permitType", "businessName", "businessAddressConcat")
HEADINGS = ("Inspection Date", "Purpose", "Grade", "Status", "Priority Violation")
PERMIT_NUMBER, PURPOSE, INSPECTED = "Permit Number", "Inspection Purpose", "Inspection Date"
CITED_NUMBER, CITED_RULE, COMMENTS = "Violation #:", "Description:", "Comments:"
PRIORITY_MARK = "PRIORITY VIOLATION"
SAID_TITLE = "Inspector's comments"
# The sentence on nearly every report, and the one on every page's grade card: neither says anything happened.
ROUTINE = re.compile(
    r"no county legal action will result from this inspection"
    r"|any legal action for a pattern of non-compliance or permit suspension results in a d",
    re.IGNORECASE,
)
# What in the general comments may tell of a closure or suspension; the rest of them names people and isn't saved.
CLOSING = re.compile(
    r"legal action|(?<![-\w])(?:clos(?:e|ed|es|ing|ure|ures)|cease\w*|ceasing|cessation|re-?open\w*)\b"
    r"|suspen|imminent|health (?:hazard|risk)",
    re.IGNORECASE,
)
# "Suspension has been lifted" with its misspellings, and one "Lifting Immediate Suspension".
LIFTED = re.compile(
    r"suspension (?:(?:has (?!not )\w+|was|is) )?lifted|^lifting (?:immediate )?suspension", re.IGNORECASE
)
# "talked with the manager, Pat." -> "talked with the manager."
NAMED = re.compile(r"\b((?i:manager|owner|operator|person in charge|pic|chef)), [A-Z][a-z]+(?=[.,;])")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=[a-z0-9][.!?])(?=[A-Z])")  # some run together
NO_RESULT = "No overall result given"
NOT_GRADED = "R"  # printed in the grade's place at a re-inspection
LETTERS = ("Cutting Edge A+", "A", "B", "C", "D")
COMPLETED, STILL_OWED, CORRECTED = "completed", "re-inspection required", "re-inspection completed"
KNOWN_STATUSES = (COMPLETED, STILL_OWED, CORRECTED)
UNAVAILABLE = "Data Not Currently Available"  # what a report's page says when the county can't load it
SUSPENSION = "Food Immediate Suspension"  # the purpose of the inspection that suspends a permit
OPEN_AGAIN, OPEN_AND_OWED = "Suspension lifted", "Suspension lifted; re-inspection required"  # by a report's comments
TRAINING = "Food AMC Trainings"  # a class for the staff: the county lists it among the inspections
SUSPENDED_THEN, LIFTED_THEN = "1", "2"  # their turns on one day, after the inspection that led to them
LOWER_GRADES = ("B", "C", "D")
# The grades count violations: the county's "Grade Card Information", on every permit and report page. A D also
# follows legal action, which the county doesn't call a closure. It defines no status. A suspended place's closed sign
# stays up until the violation is corrected: Environmental Health Code, chapter I, regulation 7.
STATUSES = status_table(
    {
        "Cutting Edge A+": GOOD,
        "A": GOOD,
        "B": FIXES_OWED,
        "C": FIXES_OWED,
        "D": Meaning(State.FAILING, Doors.UNKNOWN),
        "Not Participating": NO_GRADE,
        "NP": NO_GRADE,
        "Re-inspection required": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "Re-Inspection Completed": NO_GRADE,
        NO_RESULT: NO_GRADE,
        SUSPENSION: CLOSED,
        OPEN_AGAIN: Meaning(State.NO_GRADE, Doors.OPEN),  # what closed it is fixed; not a pass
        OPEN_AND_OWED: FIXES_OWED,
    }
)


@dataclass(frozen=True)
class Walk:
    """One fetch: its visitor, the first day wanted and today."""

    session: forms.Session[Page]
    since: date
    today: date

    def turn(self, key: str, days: int) -> int:
        """A number that changes every `days` days, on another day for each key."""
        return (self.today.toordinal() + zlib.crc32(key.encode()) % days) // days


def fetch(saver: Saver, since: date) -> None:
    """Save the list of food permits, each one's inspections since the date, and the reports that say what was cited."""
    saver.pause_seconds = max(saver.pause_seconds, PAUSE_SECONDS)
    walk = Walk(forms.Session(saver, saver.user_agent, Page), since, today_utc().date())
    for permit in _permits(walk):
        for row in _to_report(_inspections(walk, permit)):
            _save_report(walk, row)


def _permits(walk: Walk) -> list[str]:
    """Every food permit's number."""
    searches = [("Zip", str(code)) for code in ZIPS] + [("BusinessName", part) for part in NAME_PARTS]
    sizes: list[int] = []
    found: dict[str, None] = {}
    for field, value in searches:
        rows = _search(walk, field, value)
        sizes.append(len(rows))
        found.update(dict.fromkeys(text(row, "permitId") for row in rows if _is_food(row)))
    _expect_whole(sizes)
    if not found:
        msg = "Maricopa County: no search found a food permit"
        raise SourceError(msg)
    return list(found)


def _search(walk: Walk, field: str, value: str) -> list[Row]:
    url = f"{SITE}/Search/Results"
    name = f"{PLACES}-{field}-{value}-{walk.turn(value, LIST_DAYS)}.json"

    def ask() -> list[Row]:
        form = {"draw": "1", f"licenseSearchParams[{field}]": value}
        page = walk.session.ask(url, form, _expect_rows)
        rows = json.loads(page.body)["data"]
        return [{column: row[column] for column in LISTED} for row in rows]

    return forms.once(walk.session.saver, name, f"{url}?{field}={value}", ask)


def _expect_rows(page: Page) -> None:
    if not page.body.lstrip().startswith(b'{"data":['):
        msg = f"{page.url}: not a list of permits"
        raise WrongPageError(msg)


def _expect_whole(sizes: list[int]) -> None:
    """The county prints no count, so stop at sizes that look like a limit."""
    most = max(sizes)
    round_number = any(size and not size % ROUND_LIMIT for size in sizes)
    if round_number or (most >= ROUND_LIMIT and sizes.count(most) > 1):
        msg = f"Maricopa County: lists of {sorted(sizes)[-len(NAME_PARTS) :]} permits look cut off at a limit"
        raise SourceError(msg)


def _is_food(row: Row) -> bool:
    return text(row, "permitType").startswith(FOOD_TYPES)


def _inspections(walk: Walk, permit: str) -> list[Row]:
    """The permit's inspections since the date."""
    url = f"{SITE}/Permit/PermitResults/{permit}"
    name = f"{PERMITS}-{permit}-{walk.turn(permit, PERMIT_DAYS)}.json"

    def ask() -> list[Row]:
        page = walk.session.ask(url, check=lambda shown: _expect_permit(shown, permit))
        rows = _listed(page, permit)
        return [row for row in rows if us_day(row, "On") >= walk.since.isoformat()]

    return forms.once(walk.session.saver, name, url, ask)


def _expect_permit(page: Page, permit: str) -> None:
    shown = [words(heading) for heading in page.tree.xpath("//h1")]
    if shown != [f"Inspections for {permit}"]:
        msg = f"{page.url}: asked for {permit} and was shown {shown}"
        raise WrongPageError(msg)


def _listed(page: Page, permit: str) -> list[Row]:
    """Every row of the permit's table, checked against the count the page prints."""
    tables = page.tree.xpath(f"//table[thead//th[normalize-space()='{HEADINGS[0]}']]")
    counts = page.tree.xpath("//p[contains(., 'Inspections Retrieved')]")
    if len(tables) != 1 or len(counts) != 1:
        msg = f"{page.url}: no table of inspections or no count of them"
        raise SourceError(msg)
    shown = [words(cell) for cell in tables[0].xpath("./thead/tr/th")]
    if tuple(shown[: len(HEADINGS)]) != HEADINGS:
        msg = f"{page.url}: the table's columns are now {shown}"
        raise SourceError(msg)
    rows = [_row(line, permit) for line in tables[0].xpath("./tbody/tr")]
    forms.expect_all(page.url, len(rows), int(words(counts[0]).split()[0]))
    return rows


def _row(line: HtmlElement, permit: str) -> Row:
    cells = [words(cell) for cell in line]
    links = line.xpath(f".//a[starts-with(@href, '/Inspection/{permit}/')]/@href")
    if len(links) != 1:
        msg = f"{permit}: an inspection without a link to its report"
        raise SourceError(msg)
    named = dict(zip(("On", "Purpose", "Grade", "Status", "Priority"), cells, strict=False))
    return {"Permit": permit, "Id": links[0].rpartition("/")[2], **named}


def _to_report(rows: list[Row]) -> list[Row]:
    """The inspections whose reports are needed: on the day of a suspension all of them, as one may lift it."""
    suspended = {text(row, "On") for row in rows if text(row, "Purpose") == SUSPENSION}
    return [row for row in rows if text(row, "On") in suspended or _needs_report(row)]


def _needs_report(row: Row) -> bool:
    """A priority violation, a lower grade or a status other than plain Completed; the rest aren't asked for."""
    return _counts_priority(row) or text(row, "Grade") in LOWER_GRADES or text(row, "Status").casefold() != COMPLETED


def _counts_priority(row: Row) -> bool:
    return text(row, "Priority") not in ("", "0")


def _key(row: Row) -> str:
    return f"{row['Permit']}-{row['Id']}"


def _save_report(walk: Walk, row: Row) -> None:
    """Save what the report says; one the county can't show now isn't saved, so the next fetch asks again.

    One that leaves out the violations it counts is kept, and asked again when its turn comes round.
    """
    url, name, saver = _link(row), f"{REPORTS}-{_key(row)}", walk.session.saver
    silent = f"{name}-{SILENT}-{walk.turn(_key(row), PERMIT_DAYS)}"
    if any(saver.reuse(url, f"{known}.json") is not None for known in (name, silent)):
        return
    page = walk.session.ask(url, check=lambda shown: _expect_report(shown, row))
    if _unavailable(page):
        saver.skip(url)
        return
    cited = _cited(page)
    is_silent = not cited and _counts_priority(row) and text(row, "Status").casefold() != CORRECTED
    report = [{"Key": _key(row), "Cited": cited, "Said": _said(page)}]
    saver.keep(json.dumps(report).encode(), f"{silent if is_silent else name}.json", url)
    if is_silent:
        _expect_few_silent(saver)


def _expect_few_silent(saver: Saver) -> None:
    reports = [file["file"] for file in saver.files if file["file"].startswith(REPORTS)]
    silent = sum(f"-{SILENT}-" in name for name in reports)
    if silent > MOST_FAILED and silent > len(reports) * MOST_SILENT_SHARE:
        msg = (
            f"Maricopa County: {silent} of {len(reports)} reports don't describe what they count; has the page changed?"
        )
        raise SourceError(msg)


def _unavailable(page: Page) -> bool:
    return not page.tree.xpath("//div[@id='Violations']") and UNAVAILABLE in words(page.tree)


def _field(page: Page, label: str) -> str:
    found = page.tree.xpath(f"//div[span[@class='fw-bold'][normalize-space()='{label}']]")
    return words(found[0]).removeprefix(label).strip() if found else ""


def _expect_report(page: Page, row: Row) -> None:
    shown = [_field(page, label) for label in (PERMIT_NUMBER, INSPECTED, PURPOSE)]
    asked = [text(row, column) for column in ("Permit", "On", "Purpose")]
    if shown != asked:
        msg = f"{page.url}: asked for {asked} and was shown {shown}"
        raise WrongPageError(msg)


def _cited(page: Page) -> list[Row]:
    """Each violation: its item number, the item in words and every comment under it."""
    sections = page.tree.xpath("//div[@id='Violations']")
    if not sections:
        msg = f"{page.url}: no place for violations"
        raise SourceError(msg)
    cited: list[Row] = []
    for line in sections[0].iterchildren("p"):
        _read_line(line, cited)
    return cited


def _read_line(line: HtmlElement, cited: list[Row]) -> None:
    """Add one paragraph of the violations to what is read so far."""
    printed = words(line)
    if printed.startswith(CITED_NUMBER):
        cited.append({"Code": printed.removeprefix(CITED_NUMBER).strip(), "Rule": "", "Notes": [], "Priority": False})
        return
    if not printed or printed == COMMENTS:
        return
    if not cited:
        msg = f"a comment before any violation: {printed[:80]!r}"
        raise SourceError(msg)
    if printed.startswith(CITED_RULE):
        cited[-1]["Rule"] = printed.removeprefix(CITED_RULE).strip()
        return
    cited[-1]["Notes"].append(_unnamed(printed))
    cited[-1]["Priority"] |= printed.startswith(PRIORITY_MARK)


def _unnamed(note: str) -> str:
    """The note without the name of a person it met."""
    return NAMED.sub(r"\1", note)


def _said(page: Page) -> list[str]:
    """The general comments' sentences about closing, suspending or legal action."""
    boxes = page.tree.xpath("//div[@id='linkify']")
    if not boxes:
        msg = f"{page.url}: no place for comments"
        raise SourceError(msg)
    sentences = (sentence for line in lines(boxes[0]) for sentence in SENTENCE_END.split(line))
    return [redact(_unnamed(sentence)) for sentence in sentences if CLOSING.search(ROUTINE.sub("", sentence))]


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection of each listed permit; a training isn't one."""
    places = {text(row, "permitId"): row for row in saved_rows(folder, PLACES)}
    reports = {report["Key"]: report for report in saved_rows(folder, REPORTS)}
    for row in saved_rows(folder, PERMITS):
        if text(row, "Purpose") != TRAINING:
            yield _visit(row, places[row["Permit"]], reports.get(_key(row), {}))


def _split_address(whole: str) -> tuple[str, str]:
    """'613 N 4TH AVE PHOENIX AZ 85003' -> the street with its town, and the zip; some print no zip."""
    head, state, tail = f" {' '.join(whole.split())} ".rpartition(" AZ ")
    return (head.strip(), tail.strip()[: len("85003")]) if state else (tail.strip(), "")


def _lifts(report: Row) -> bool:
    return any(LIFTED.search(sentence) for sentence in report.get("Said", []))


def _result(row: Row, report: Row) -> str:
    """The county's grade where it gives one, else a suspension lifted, else its status.

    An unfamiliar status is passed on as it is.
    """
    grade, status = text(row, "Grade"), text(row, "Status")
    if text(row, "Purpose") == SUSPENSION:
        return SUSPENSION
    if status.casefold() not in KNOWN_STATUSES:
        return status
    if grade in LETTERS:
        return grade
    if _lifts(report):
        return OPEN_AND_OWED if status.casefold() == STILL_OWED else OPEN_AGAIN
    if status.casefold() != COMPLETED:
        return status
    return NO_RESULT if grade in ("", NOT_GRADED) else grade


def _link(row: Row) -> str:
    return f"{SITE}/Inspection/{row['Permit']}/{row['Id']}"


def _order(row: Row, report: Row) -> str:
    """Where an inspection comes in its day; the county's own order within a day isn't kept to."""
    if text(row, "Purpose") == SUSPENSION:
        return SUSPENDED_THEN
    return LIFTED_THEN if _lifts(report) or text(row, "Status").casefold() == CORRECTED else ""


def _findings(row: Row, report: Row) -> tuple[Finding, ...]:
    """What a report cited, then what its comments said of closing; without one, only the count of the list."""
    suspends = text(row, "Purpose") == SUSPENSION
    cited = [
        Finding(found["Rule"], found["Code"], " ".join(found["Notes"]), found["Priority"] or suspends)
        for found in report.get("Cited", [])
    ]
    if not cited and _counts_priority(row):
        cited = [Finding(forms.UNDESCRIBED.format("Priority", text(row, "Priority")), serious=True)]
    return (*cited, *(Finding(SAID_TITLE, note=sentence) for sentence in report.get("Said", [])))


def _visit(row: Row, place: Row, report: Row) -> Visit:
    address, zip_code = _split_address(text(place, "businessAddressConcat"))
    return Visit(
        id=_key(row),
        place_id=row["Permit"],
        name=text(place, "businessName"),
        address=address,
        zip=zip_code,
        date=us_day(row, "On"),
        kind=text(row, "Purpose"),
        result=_result(row, report),
        link=_link(row),
        order=_order(row, report),
        findings=_findings(row, report),
    )


AGENCY = Agency(
    id="maricopa-county",
    name="Maricopa County Environmental Services Department",
    area="Maricopa County (Phoenix), Arizona",
    state="AZ",
    page_url=SEARCH_PAGE,
    statuses=STATUSES,
    undefined=("Re-inspection required",),
    fetch=fetch,
    read=read,
    caution=(
        "Violations are shown only where the county counts a priority violation, grades B, C or D, or notes a "
        "re-inspection, so other inspections may have had minor ones. Grades are voluntary. A new inspection can take "
        "a month to appear. A suspended permit is shown closed, and open again where a report says so; "
        "other comments on closing are only quoted."
    ),
)
