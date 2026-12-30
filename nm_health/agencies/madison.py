# Copyright (c) 2026 nm_health contributors
"""Public Health Madison & Dane County: the list of places, each place's inspections, then what each one cited."""

import json
import re
from collections.abc import Callable, Iterator
from datetime import date
from functools import cache
from pathlib import Path
from urllib.parse import urljoin

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, us_day
from nm_health.agencies.forms import Page, WrongPageError, lines, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, FIXES_OWED, NO_GRADE, Doors, Meaning, status_table
from nm_health.viewmodel import redact

URL = "https://publichealthmdc.com/HealthInspections/"
PAUSE_SECONDS = 2.0
CONTENT = "ctl00$MainContent$"  # the software puts this before the name of every field and button
PLACES, PLACE, INSPECTION = "places", "place", "inspection"
NO_NAME = "Name not given"
NO_RESULT = "No overall result given"
REINSPECT, NO_REINSPECT = "Reinspection Required", "No Reinspection Required"
SUSPENDED = "Immediate Suspension"
# The department defines none of these. Not needing another visit isn't said to be a pass. A place whose license is
# suspended "must immediately cease all operations": https://publichealthmdc.com/documents/shared_food_facility_agreement.pdf
STATUSES = status_table(
    {
        REINSPECT: Meaning(FIXES_OWED.state, Doors.UNKNOWN),
        NO_REINSPECT: NO_GRADE,
        SUSPENDED: CLOSED,
        NO_RESULT: NO_GRADE,
    }
)
# Left out: pools, hotels, bed and breakfasts, tattoo and body piercing.
FOOD_TYPES = frozenset(
    {
        "Primarily Restaurant",
        "Retail Food Establishment",
        "Restaurant Mobile Cart",
        "Restaurant Mobile Base",
        "Retail Mobile Cart",
        "Retail Mobile Base",
        "Farmers Market",
        "Establisment Type not defined",  # the site's spelling: mostly pantries, taverns and shops
    }
)
POSTBACK = re.compile(r"__doPostBack\('([^']+)'")
COUNTED = re.compile(r"- (\d+)$")
CITY_LINE = re.compile(r"^(.*), W[Ii] ?([\d-]*)$")
HISTORY_CELLS = 3  # type, date, result
TITLE_SUFFIX = "Inspection Report"
NONE_LISTED = "There were no Inspections associated with"
OBSERVED, CODE, CATEGORY = "Observation:", "Code reference:", "Category"
ACTION, REPEAT = "Action taken notes:", "Repeat Violation:"
LABELS = (OBSERVED, "Corrective action:", CODE, ACTION, REPEAT, "Corrected Onsite:")
# Inspectors type the labels, so one may be "Observations:".
LABELLED = {label: re.compile(rf"{label.rstrip(':')}s?\s*:", re.IGNORECASE) for label in LABELS}
UNLABELLED = ""  # what is said before any label
Session = forms.Session[Page]


def fetch(saver: Saver, since: date) -> None:
    """Save the food places, then each one's inspections, then each inspection since the date."""
    saver.pause_seconds = PAUSE_SECONDS
    session = Session(saver, saver.user_agent, Page)
    listing = _listing(session)
    places = [place for place in _places(listing) if place["Type"] in FOOD_TYPES]
    saver.keep(json.dumps(places).encode(), f"{PLACES}-{today_utc().date()}.json", URL)
    for place in places:
        _fetch_place(session, listing, place, since)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per saved inspection."""
    places = {row["Place"]: row for row in saved_rows(folder, PLACES)}
    for row in saved_rows(folder, INSPECTION):
        yield _visit(row, places[row["Place"]])


def _found(page: Page, element_id: str) -> HtmlElement | None:
    found = page.tree.xpath("//*[@id=$wanted]", wanted=element_id)
    return found[0] if found else None


def _shown(page: Page, element_id: str) -> str:
    found = _found(page, element_id)
    return "" if found is None else words(found)


def _expect_element(page: Page, element_id: str) -> None:
    if _found(page, element_id) is None:
        msg = f"{page.url}: the page has no {element_id}"
        raise WrongPageError(msg)


def _press(session: Session, page: Page, fields: dict[str, str], check: Callable[[Page], None], url: str = "") -> Page:
    """What the page's form answers when it is sent back with these fields."""
    action = url or urljoin(page.url, page.tree.forms[0].get("action", ""))
    return session.ask(action, {**page.filled(), **fields}, check)


def _listing(session: Session) -> Page:
    """Every licensed place: a search for "%" matches all names."""
    home = session.ask(URL, None, lambda page: _expect_element(page, "MainContent_txtSearchEstablishment"))
    fields = {f"{CONTENT}txtSearchEstablishment": "%", f"{CONTENT}btnSearch": "Search"}
    return _press(session, home, fields, lambda page: _expect_element(page, "MainContent_tblEstablishment"), URL)


def _target(link: HtmlElement) -> str:
    found = POSTBACK.search(link.get("href", ""))
    if found is None:
        msg = f"a link without its button: {words(link)!r}"
        raise SourceError(msg)
    return found[1]


def _places(listing: Page) -> list[Row]:
    rows = listing.tree.xpath("//table[@id='MainContent_tblEstablishment']//tr[td]")
    if not rows:
        msg = f"{listing.url}: the list of every place is empty"
        raise SourceError(msg)
    return [_place(row) for row in rows]


def _place(row: HtmlElement) -> Row:
    name_cell, address_cell, type_cell = row.findall("td")
    link = name_cell.find("a")
    if link is None:
        msg = f"a listed place without its button: {words(row)!r}"
        raise SourceError(msg)
    target = _target(link)
    address = [" ".join(line.split()) for line in address_cell.text_content().strip().split("\n")]
    town = CITY_LINE.match(address[-1])
    return {
        "Place": target.rsplit("$", 1)[-1],
        "Target": target,
        "Name": words(name_cell),
        "Address": words(address_cell),
        "Street": " ".join(address[:-1] if town else address),
        "City": town[1] if town else "",
        "Zip": town[2] if town else "",
        "Type": words(type_cell),
    }


def _letters(name: str) -> str:
    """The name without punctuation: the list drops some, such as the # of "Ace Hardware #677"."""
    return "".join(filter(str.isalnum, name.casefold()))


def _expect_heading(page: Page, place: Row) -> None:
    shown = _shown(page, "MainContent_lblEstablishment")
    address = _shown(page, "MainContent_lblAddress")
    if (_letters(shown), address) != (_letters(place["Name"] + TITLE_SUFFIX), place["Address"]):
        msg = f"asked for {place['Place']} and was shown {shown!r} at {address!r}"
        raise WrongPageError(msg)


def _fetch_place(session: Session, listing: Page, place: Row, since: date) -> None:
    """A place's inspections are asked for once a day, and each inspection only once."""

    @cache
    def shown() -> Page:
        fields = {"__EVENTTARGET": place["Target"]}
        return _press(session, listing, fields, lambda page: _expect_heading(page, place))

    name = f"{PLACE}-{place['Place']}-{today_utc().date()}.json"
    for row in forms.once(session.saver, name, URL, lambda: _history(shown(), place)):
        if row["Date"] >= since.isoformat():
            _fetch_inspection(session, shown, place, row)


def _history(page: Page, place: Row) -> list[Row]:
    table = _found(page, "MainContent_tblInspection")
    if table is None and NONE_LISTED in _shown(page, "content"):
        return []
    if table is None:
        msg = f"{page.url}: {place['Place']} shows no table of inspections"
        raise SourceError(msg)
    return [_past(row, place) for row in table.xpath(".//tr[td]")]


def _past(row: HtmlElement, place: Row) -> Row:
    cells = row.findall("td")
    link = row.find(".//a")
    if link is None or len(cells) != HISTORY_CELLS:
        msg = f"{place['Place']}: a line of the history that isn't an inspection: {words(row)!r}"
        raise SourceError(msg)
    target = _target(link)
    return {
        "Inspection": target.rsplit("$", 1)[-1],
        "Target": target,
        "Place": place["Place"],
        "Kind": words(cells[0]),
        "Date": us_day({"Date": words(cells[1])}, "Date"),
        "Result": words(cells[2]),
    }


def _fetch_inspection(session: Session, shown: Callable[[], Page], place: Row, row: Row) -> None:
    def ask() -> list[Row]:
        fields = {"__EVENTTARGET": row["Target"]}
        first = _press(session, shown(), fields, lambda page: _expect_violations(page, place, row))
        return [{**row, "Findings": _findings(session, first, place, row)}]

    forms.once(session.saver, f"{INSPECTION}-{row['Inspection']}.json", URL, ask)


def _expect_violations(page: Page, place: Row, row: Row) -> None:
    _expect_element(page, "MainContent_rblCDC")
    _expect_heading(page, place)
    kind, _, day = _shown(page, "MainContent_lblInspection").rpartition(" on ")
    if kind != row["Kind"] or us_day({"Date": day}, "Date") != row["Date"]:
        msg = f"asked for the {row['Kind']} of {row['Date']} and was shown {kind!r} of {day!r}"
        raise WrongPageError(msg)


def _counts(page: Page) -> tuple[int, int]:
    """How many priority violations and how many in all, as the page's two choices say."""
    labels = page.tree.xpath("//*[@id='MainContent_rblCDC']//label")
    found = [match for label in labels if (match := COUNTED.search(words(label)))]
    if len(found) != len(("priority", "all")):
        msg = f"{page.url}: the page doesn't count its violations"
        raise SourceError(msg)
    priority, everything = (int(match[1]) for match in found)
    return priority, everything


def _cited(page: Page, expected: int) -> list[Row]:
    """The table's violations: a row with the item, then a row with what is said of it."""
    titles = page.tree.xpath("//table[@id='MainContent_tblViolation']//td[@class='ViolationColumn']")
    details = page.tree.xpath("//table[@id='MainContent_tblViolation']//td[@class='FullColumn']")
    forms.expect_all(page.url, len(titles), expected)
    forms.expect_all(page.url, len(details), expected)
    return [_violation(words(title), lines(detail)) for title, detail in zip(titles, details, strict=True)]


def _sections(printed: list[str]) -> dict[str, str]:
    """The labelled parts; the unlabelled line after the code is the kind of violation."""
    found: dict[str, str] = {}
    current = UNLABELLED
    for line in printed:
        label = next((label for label, typed in LABELLED.items() if typed.match(line)), "")
        current = label or current
        said = LABELLED[label].sub("", line, count=1) if label else line
        found[current] = f"{found.get(current, '')} {said.strip()}".strip()
        current = CATEGORY if label == CODE else current
    return found


def _violation(title: str, printed: list[str]) -> Row:
    parts = _sections(printed)
    observed = parts.get(OBSERVED) or parts.get(UNLABELLED)
    if not observed:
        msg = f"a violation without its observation: {title!r}"
        raise SourceError(msg)
    action = parts.get(ACTION, "")
    note = [observed, f"Action taken: {action}" if action else ""]
    note.append("Repeat violation." if parts.get(REPEAT) == "Yes" else "")
    return {"Code": parts.get(CODE, ""), "Text": title, "Note": redact(" ".join(filter(None, note)))}


def _show_all(session: Session, first: Page, place: Row, row: Row) -> Page:
    """The same page after "Show All Violations" is chosen."""
    choice = first.tree.xpath("//input[@id='MainContent_rblCDC_1']/@value")
    if not choice:
        msg = f"{first.url}: the page doesn't offer all violations"
        raise SourceError(msg)
    fields = {"__EVENTTARGET": f"{CONTENT}rblCDC$1", f"{CONTENT}rblCDC": choice[0]}
    return _press(session, first, fields, lambda page: _expect_violations(page, place, row))


def _findings(session: Session, first: Page, place: Row, row: Row) -> list[Row]:
    """The page opens showing only the priority ones; when there are more, ask it for all of them."""
    priority, everything = _counts(first)
    urgent = _cited(first, priority)
    if priority == everything:
        return [{**item, "Serious": True} for item in urgent]
    full = _show_all(session, first, place, row)
    return _flagged(_cited(full, everything), urgent, full.url)


def _flagged(cited: list[Row], urgent: list[Row], url: str) -> list[Row]:
    unmatched = list(urgent)
    flagged = []
    for item in cited:
        serious = item in unmatched
        if serious:
            unmatched.remove(item)
        flagged.append({**item, "Serious": serious})
    if unmatched:
        msg = f"{url}: {len(unmatched)} priority violations are missing from the full list"
        raise SourceError(msg)
    return flagged


def _visit(row: Row, place: Row) -> Visit:
    return Visit(
        id=row["Inspection"],
        place_id=row["Place"],
        name=place["Name"] or NO_NAME,
        address=place["Street"],
        city=place["City"],
        zip=place["Zip"],
        date=row["Date"],
        order=row["Inspection"],
        kind=row["Kind"],
        result=row["Result"] or NO_RESULT,
        link=URL,
        findings=tuple(Finding(f["Text"], f["Code"], f["Note"], f["Serious"]) for f in row["Findings"]),
    )


AGENCY = Agency(
    id="madison",
    name="Public Health Madison & Dane County",
    area="Madison and Dane County, Wisconsin",
    state="WI",
    page_url=URL,
    statuses=STATUSES,
    undefined=(REINSPECT,),
    fetch=fetch,
    read=read,
    caution=(
        "The department says only whether it will come back, not whether a place passed. A suspended license is shown "
        "as closed; other closures are told only in the inspector's notes. "
        "Pools, hotels, bed and breakfasts and body art are left out. Its links open the search page, not the one "
        "inspection."
    ),
)
