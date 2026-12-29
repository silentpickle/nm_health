# Copyright (c) 2026 nm_health contributors
"""Washington, DC: a search that lists a day's inspections by place, and one report page per inspection."""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlsplit

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.forms import Page, WrongPageError, lines, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, NO_GRADE, Doors, Meaning, State, status_table
from nm_health.viewmodel import redact

SITE = "https://dc.healthinspections.us"
SEARCH_URL = f"{SITE}/index.cfm"
SEARCH_PAGE = f"{SITE}/?a=Inspections"
EVERY_PLACE = {
    "a": "Inspections",
    "inputEstabName": "",
    "inputPermitType": "ANY",
    "inputInspType": "ANY",
    "inputWard": "ANY",
    "inputQuad": "ANY",
    "btnSearch": "Search",
}
US_DATE, LONG_DATE = "%m/%d/%Y", "%A, %B %d, %Y"
PAUSE_SECONDS = 2  # asked faster, the server answers 503
MOST_A_DAY = 301  # the search prints no count; a three-week answer this long was complete

INSPECTIONS, REPORT = "inspections", "report"
RESULTS, NONE_FOUND = "divInspectionSearchResults", "No Inspection results found"
REPORT_LINKS = ".//a[contains(@href, '_paper_food_inspection_report')]"
TYPE_LABEL, VENDING = "Type:", "Mobile Vending"
VENDOR = re.compile(
    r"^\W*(\d*)\W*VENDOR\b", re.IGNORECASE
)  # a vendor's name is often a person's, and the address their home
STATE_AND_ZIP = re.compile(r",? [A-Z]{2} (\d{5}(?:-\d{4})?)$")

ITEMS = 56  # numbered items on the report's checklist
ITEM_CELLS = 8  # IN, OUT, N/A, N/O, number, item, corrected on site, repeat
NUMBER_CELL, ITEM_CELL, REPEAT_CELL = 4, 5, 7
CHOICES, CHOSEN, UNTICKED = 4, "underline", "#FFFFFF"
KINDS = ("Priority", "Priority Foundation", "Core")
COUNT_CELLS = (1, 3, 5)  # violations, corrected on site, repeat
OBSERVATION_CELLS = 3  # what was seen, the section, the rule's text
COMMENTS = "Inspector Comments:"
PRIORITY_MARK = re.compile(r"(?<![A-Za-z])P(?![A-Za-z])")  # "Pf" marks a Priority Foundation rule
CLOSING = re.compile(r"clos(?:ed|ure)|summar|suspen|restor|revok|cease|enforcement", re.IGNORECASE)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
REPEATED = "(Repeat violation)"

NUMBER, PLACE, NAME, ADDRESS, KIND, ON = "Inspection", "Place", "Name", "Address", "Kind", "Date"
CODE, RULE, NOTE, SERIOUS = "Code", "Rule", "Note", "Serious"
FINDINGS, COUNTS, SAID = "Findings", "Counts", "Said"

# The inspector's comments are the only place a closure is told: "SUMMARY SUSPENSION for no hot water ... Your School
# Cafeteria Unit has been closed". A later inspection, not always one called "Restoration", gives the license back or
# says "license has not been restored".
# "All food service operations must cease immediately": https://dchealth.dc.gov/node/1341026
SUSPENDING = re.compile(r"^SUMMARY SUSPENSION\b|\bhas been closed\b")
NOT_RESTORED = re.compile(r"\bnot (?:been |yet been )?restored\b", re.IGNORECASE)
RESTORING = re.compile(
    r"^restored\b|\b(?:establishment|restaurant|license|cafeteria|total|facility) (?:(?:has been|is|was) )?restored\b"
    r"|\bapproved for the restoration\b",
    re.IGNORECASE,
)
NO_RESULT, SUSPENDED, RESTORED = "No overall result given", "Summary suspension", "License restored"
STILL_SUSPENDED = "License not restored"
STATUSES = status_table(
    {
        NO_RESULT: NO_GRADE,
        SUSPENDED: CLOSED,
        STILL_SUSPENDED: CLOSED,
        RESTORED: Meaning(State.NO_GRADE, Doors.OPEN),
    }
)


@dataclass(frozen=True)
class Listed:
    """One inspection in a search's answer. Its report's address carries sign-in details and is never saved."""

    row: Row
    printed_name: str
    report: str


def fetch(saver: Saver, since: date) -> None:
    """Save each day's inspections, and what each one's report cites."""
    slow = replace(saver, pause_seconds=PAUSE_SECONDS)
    session = forms.Session(slow, slow.user_agent, Page)
    for passed in range((today_utc().date() - since).days + 1):
        _save_day(session, since + timedelta(days=passed))


def _save_day(session: forms.Session[Page], day: date) -> None:
    listed = _search(session, day)
    for inspection in listed:
        _save_report(session, inspection)
    rows = json.dumps([one.row for one in listed]).encode()
    session.saver.keep(rows, f"{INSPECTIONS}-{day}.json", SEARCH_PAGE)


def _search(session: forms.Session[Page], day: date) -> list[Listed]:
    asked = {**EVERY_PLACE, "startDate": day.strftime(US_DATE), "endDate": day.strftime(US_DATE)}
    page = session.ask(SEARCH_URL, asked, lambda shown: _expect_day(shown, day))
    listed = list(_listed(page))
    forms.expect_all(f"DC on {day}", len(listed), len(page.tree.xpath(REPORT_LINKS)))
    if len(listed) >= MOST_A_DAY:
        msg = f"DC on {day}: {len(listed)} inspections, more than the search is known to list whole"
        raise SourceError(msg)
    return listed


def _expect_day(page: Page, day: date) -> None:
    other = [words(link) for link in page.tree.xpath(REPORT_LINKS) if _kind_and_day(link)[1] != day.isoformat()]
    if other:
        msg = f"DC: asked for {day} and was shown {other[0]!r}"
        raise WrongPageError(msg)


def _kind_and_day(link: HtmlElement) -> tuple[str, str]:
    """'Follow-up: Monday, December 07, 2026' -> ('Follow-up', '2026-12-07')."""
    kind, _, printed = words(link).rpartition(": ")
    return kind, datetime.strptime(printed, LONG_DATE).date().isoformat()  # noqa: DTZ007 - a day, no time


def _results(page: Page) -> list[HtmlElement]:
    """Each place the search found."""
    boxes = page.tree.xpath(f"//div[@id='{RESULTS}']")
    places: list[HtmlElement] = boxes[0].xpath("./ul/li") if boxes else []
    if not places and not (boxes and NONE_FOUND in words(boxes[0])):
        msg = "DC: the search gave neither inspections nor word that there are none"
        raise SourceError(msg)
    return places


def _listed(page: Page) -> Iterator[Listed]:
    for place in _results(page):
        yield from _place(page, place)


def _place(page: Page, place: HtmlElement) -> Iterator[Listed]:
    name = _one(place, "./h3/a[contains(@href, 'permitID=')]")
    printed = [" ".join(part.split()) for part in place.xpath("./text()") if part.strip()]
    types = [part.removeprefix(TYPE_LABEL).strip() for part in printed if part.startswith(TYPE_LABEL)]
    links = place.xpath(REPORT_LINKS)
    if not types or not links:
        msg = f"DC: {words(name)!r} is listed without its type or its inspections"
        raise SourceError(msg)
    about = _about(words(name), printed[0], types[0])
    about[PLACE] = _asked(name.get("href", ""), "permitID")
    for link in links:
        kind, day = _kind_and_day(link)
        report = urljoin(page.url, link.get("href"))
        row = {**about, NUMBER: _asked(report, "inspectionID"), KIND: kind, ON: day}
        yield Listed(row, words(name), report)


def _about(name: str, address: str, place_type: str) -> Row:
    """What may be saved of a place: a mobile vendor keeps neither a person's name nor a home address."""
    vendor = VENDOR.match(name)
    if vendor:
        name = f"Mobile vendor {vendor[1]}".strip()
    hidden = vendor or place_type == VENDING
    return {NAME: name, ADDRESS: "" if hidden else address}


def _asked(url: str, key: str) -> str:
    found = parse_qs(urlsplit(url).query).get(key)
    if not found:
        msg = f"DC: a link without {key}"
        raise SourceError(msg)
    return found[0]


def _place_link(place: str) -> str:
    return f"{SITE}/?a=inspections&permitID={place}"


def _save_report(session: forms.Session[Page], listed: Listed) -> None:
    number, source = text(listed.row, NUMBER), _place_link(text(listed.row, PLACE))

    def ask() -> list[Row]:
        page = session.ask(listed.report, check=lambda shown: _expect_report(shown, listed))
        return [{NUMBER: number, **_report(page, number)}]

    forms.once(session.saver, f"{REPORT}-{number}.json", source, ask)


def _expect_report(page: Page, listed: Listed) -> None:
    """The report prints no inspection number, so its place, day and type must be the listed ones."""
    name = [span.tail or "" for span in page.tree.xpath("//div[span='Establishment Name']/span[1]")]
    dated = [words(part) for part in page.tree.xpath("//div[span='Date of Inspection']/div")[:3]]
    label = "normalize-space(translate(., '\xa0', ' '))='Type of Inspection'"
    kind = [words(part) for part in page.tree.xpath(f"//span[{label}]/following-sibling::div[1]")]
    year, month, dom = text(listed.row, ON).split("-")
    shown = ([" ".join(part.split()).casefold() for part in name], dated, kind)
    if shown != ([listed.printed_name.casefold()], [month, dom, year], [text(listed.row, KIND)]):
        msg = f"DC: asked for inspection {listed.row[NUMBER]} and was shown another page"
        raise WrongPageError(msg)


def _one(element: HtmlElement, path: str) -> HtmlElement:
    found: list[HtmlElement] = element.xpath(path)
    if not found:
        msg = f"DC: a page lacks an expected part: {path}"
        raise SourceError(msg)
    return found[0]


def _report(page: Page, number: str) -> Row:
    """What one report cites; nothing of the licence holder, the people present or the inspector."""
    items = _items(page.tree)
    counts = {kind: _counted(page.tree, kind) for kind in KINDS}
    seen = list(_observations(page.tree))
    _expect_all_seen(number, items, seen, sum(count[0] for count in counts.values()))
    found = [_finding(items, *observation) for observation in seen]
    explained = {observation[0] for observation in seen}
    found += [
        {CODE: "", RULE: item[RULE], NOTE: "", SERIOUS: False}
        for key, item in items.items()
        if item["Out"] and key not in explained
    ]
    return {FINDINGS: found, COUNTS: counts, SAID: _said(page.tree)}


def _expect_all_seen(number: str, items: dict[str, Row], seen: list[tuple[str, str, str, str]], counted: int) -> None:
    """A report writing up fewer than it counts must at least write up every item marked OUT."""
    out = {key for key, item in items.items() if item["Out"]}
    if not seen or {observation[0] for observation in seen} != out:
        forms.expect_at_least(f"DC inspection {number}", len(seen), counted)


def _items(tree: HtmlElement) -> dict[str, Row]:
    """The numbered checklist: the chosen answer is underlined, and a ticked box isn't white."""
    items = {}
    for row in tree.iter("tr"):
        cells = row.findall("td")
        if len(cells) != ITEM_CELLS or not words(cells[NUMBER_CELL]).rstrip(".").isdigit():
            continue
        chosen = [words(cell) for cell in cells[:CHOICES] if CHOSEN in cell.get("style", "")]
        items[words(cells[NUMBER_CELL]).rstrip(".")] = {
            RULE: words(cells[ITEM_CELL]),
            "Out": chosen == ["OUT"],
            "Repeat": UNTICKED not in _one(cells[REPEAT_CELL], "./div").get("style", ""),
        }
    forms.expect_all("DC checklist", len(items), ITEMS)
    return items


def _counted(tree: HtmlElement, kind: str) -> list[int]:
    row = _one(tree, f"//tr[td[1][normalize-space()='{kind} Violations']]")
    cells = row.findall("td")
    return [int(words(cells[at])) for at in COUNT_CELLS]


def _observations(tree: HtmlElement) -> Iterator[tuple[str, str, str, str]]:
    """Each violation: item number, what was seen, the section of the code and the rule's text."""
    table = _one(tree, "//table[tr[1]/td[1][normalize-space()='OBSERVATIONS']]")
    for row in table.findall("tr")[1:]:
        cells = [words(cell) for cell in row.findall("td")]
        if len(cells) != OBSERVATION_CELLS or not any(cells):
            continue
        number, mark, seen = cells[0].partition(". - ")
        yield (number, seen, cells[1], cells[2]) if mark else ("", cells[0], cells[1], cells[2])


def _finding(items: dict[str, Row], number: str, seen: str, code: str, rule: str) -> Row:
    item = items.get(number, {})
    note = f"{seen} {REPEATED}" if item.get("Repeat") else seen
    return {
        CODE: code,
        RULE: redact(item.get(RULE) or rule),
        NOTE: redact(note),
        SERIOUS: bool(PRIORITY_MARK.search(rule)),
    }


def _said(tree: HtmlElement) -> list[str]:
    """The inspector's sentences about closing, suspending or enforcing; the rest names people."""
    cell = _one(tree, f"//td[b[normalize-space()='{COMMENTS}']]")
    sentences = (sentence for line in lines(cell)[1:] for sentence in SENTENCE_END.split(line))
    return [redact(sentence) for sentence in sentences if CLOSING.search(sentence)]


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection."""
    reports = {text(row, NUMBER): row for row in saved_rows(folder, REPORT)}
    rows = {text(row, NUMBER): row for row in saved_rows(folder, INSPECTIONS)}
    yield from (_visit(row, reports[number]) for number, row in rows.items())


def _result(said: list[str]) -> str:
    """Whether the inspector's comments suspend or restore the license; most do neither.

    A refusal comes first, then a restoration, because both may repeat the suspension's words.
    """
    for result, told in ((STILL_SUSPENDED, NOT_RESTORED), (RESTORED, RESTORING), (SUSPENDED, SUSPENDING)):
        if any(map(told.search, said)):
            return result
    return NO_RESULT


def _visit(row: Row, report: Row) -> Visit:
    address = text(row, ADDRESS)
    zip_code = STATE_AND_ZIP.search(address)
    cited = [Finding(f[RULE], f[CODE], f[NOTE], f[SERIOUS]) for f in report[FINDINGS]]
    said = [Finding(COMMENTS.rstrip(":"), note=sentence) for sentence in report[SAID]]
    return Visit(
        id=text(row, NUMBER),
        place_id=text(row, PLACE),
        name=text(row, NAME),
        address=address,  # street and city, which nothing separates reliably
        zip=zip_code[1] if zip_code else "",
        date=text(row, ON),
        order=text(row, NUMBER),
        kind=text(row, KIND),
        result=_result(report[SAID]),
        link=_place_link(text(row, PLACE)),
        findings=tuple(cited + said),
    )


AGENCY = Agency(
    id="washington-dc",
    name="DC Health",
    area="Washington, DC",
    state="DC",
    page_url=SEARCH_PAGE,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="DC Health gives no grade or overall result. Closures are shown where the inspector's comments say the "
    "license was summarily suspended. That means only that the place was closed that day: without a later report here, "
    "it may still have reopened.",
)
