# Copyright (c) 2026 nm_health contributors
"""Tulsa Health Department: each day's list of places, then each place's inspections, then each inspection."""

import base64
import re
from collections.abc import Iterator, Mapping
from datetime import date, datetime, timedelta
from functools import cached_property
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import lxml.html
from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, text, us_day
from nm_health.agencies.forms import WrongPageError, lines, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, GOOD, NO_GRADE, Doors, Meaning, State, status_table
from nm_health.viewmodel import redact

SITE = "https://ok.healthinspections.us/tulsa"
SEARCH_URL = f"{SITE}/index.cfm"
PAUSE_SECONDS = 2.0  # the server answers 503 when asked faster
PAGE_ROWS = 200  # the most one page of a search holds
US_DATE = "%m/%d/%Y"
LONG_DATE = "%B %d, %Y"
MIDNIGHT = "00:00 AM"  # what the site's own form sends
DAYS, PLACES, INSPECTIONS = "day", "place", "inspection"
NO_RESULT = "No overall result given"
# Both words are mapped without the department's definition. A "Compliance" visit follows a "Non-Compliant" one within
# weeks, and nothing says the place closed in between.
STATUSES = status_table(
    {
        "Compliant": GOOD,
        "Non-Compliant": Meaning(State.FAILING, Doors.UNKNOWN),
        NO_RESULT: NO_GRADE,
        "Voluntary Closure": CLOSED,
    }
)
FOOD_TYPES = frozenset(
    {
        "Bar",
        "Bottled Water Plants",
        "Combined Retail",
        "E1-Non-Profit",
        "E3-Health Facility",
        "E3-School",
        "E4-Charitable or Religious",
        "E4-School Conc/Snack",
        "Food Service",
        "Food Service w/ Bar",
        "Mobile-Commissary",
        "Mobile-Food Prep",
        "Mobile-Indoor Pushcart",
        "Mobile-Outdoor Pushcart",
        "Mobile-Packaged Retail",
        "Privately Owned Prisons",
        "Processor",
        "Processor Complex",
        "Processor Ice",
        "Retail",
        "Seasonal",
        "Unattended Food",
        "Water Vending",
        "Wholesale",
    }
)
TYPE_VERSION = re.compile(r" \d+\.\d+$")  # "Food Service 2.00" is food service
TYPE_LABEL = "Establishment Type:"
DATE_LABEL = "Inspection Date:"
PURPOSE_LABEL = "Inspection Purpose:"
CITY_LINE = re.compile(r"^(.*), [A-Z]{2} ([\d-]*)$")
NONE_LISTED = "No inspections exist for this establishment"
SERIOUS_GROUP = "CDC Risk Factor"
GROUPS = 3
NOTE_HEADING = "Inspector Comments"
ACTION = re.compile(r"\bAction: ([^;]+)")  # recorded beside a result that may still be "Compliant"


class Page(forms.Page):
    """One answer from the site, which writes in the Windows character set."""

    @cached_property
    def tree(self) -> HtmlElement:
        """The page as elements."""
        return lxml.html.document_fromstring(self.body.decode("cp1252", "replace"))

    def one(self, path: str) -> HtmlElement:
        """The first element at the path, which the page must have."""
        found = self.tree.xpath(path)
        if not found:
            msg = f"{self.url}: the page has no {path}"
            raise SourceError(msg)
        return found[0]


Session = forms.Session[Page]


def fetch(saver: Saver, since: date) -> None:
    """Save each day's list, then each food place's inspections, then each inspection since the date."""
    saver.pause_seconds = PAUSE_SECONDS
    session = Session(saver, saver.user_agent, Page)
    today = today_utc().date()
    last_listed: dict[str, date] = {}
    for passed in range((today - since).days + 1):
        day = since + timedelta(days=passed)
        rows = _saved_day(session, day, today)
        last_listed.update({row["Place"]: day for row in rows if _serves_food(row)})
    for place, day in last_listed.items():
        _fetch_place(session, place, day, since)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per saved inspection."""
    places = {row["Place"]: row for row in saved_rows(folder, DAYS)}
    for row in saved_rows(folder, INSPECTIONS):
        yield _visit(row, places[row["Place"]])


def _serves_food(row: Row) -> bool:
    return TYPE_VERSION.sub("", row["Type"]) in FOOD_TYPES


def _address(action: str, **numbers: str) -> str:
    """The site's address for a place or an inspection, whose question it writes in base64."""
    asked = urlencode({"action": action, **numbers})
    return f"{SITE}/facility.cfm?{base64.b64encode(asked.encode()).decode()}"


def _numbers(link: HtmlElement) -> dict[str, str]:
    """What a link to a place or an inspection asks for."""
    asked = base64.b64decode(urlsplit(link.get("href", "")).query).decode()
    return {name: values[0] for name, values in parse_qs(asked).items()}


def _search_form(day: date, start: int) -> dict[str, str]:
    ends: dict[str, str] = {}
    for end in ("startDate", "endDate"):
        ends |= {f"{end}_month": f"{day:%m}", f"{end}_day": f"{day:%d}", f"{end}_year": f"{day:%Y}"}
        ends[end] = f"{day.strftime(US_DATE)} {MIDNIGHT}"
    chosen = {"establishment": "", "address": "", "zipcode": "ANY", "precision": "LIKE", "establishmentClass": "ANY"}
    paging = {"startrow": str(start), "maxrows": str(PAGE_ROWS), "source": "advanced", "Search": "Search"}
    return {**paging, **chosen, **ends}


def _saved_day(session: Session, day: date, today: date) -> list[Row]:
    """A day's list, asked again on a later date: the department may add to it."""
    name = f"{DAYS}-{day}-asked-{today}.json"
    return forms.once(session.saver, name, SEARCH_URL, lambda: _day(session, day))


def _search_page(session: Session, day: date, start: int) -> Page:
    form = _search_form(day, start)
    return session.ask(SEARCH_URL, form, lambda shown: _expect_search(shown, form))


def _day(session: Session, day: date) -> list[Row]:
    """Every inspection the day's search counts, as the place it was at."""
    rows: list[Row] = []
    total = 1
    while len(rows) < total:
        page = _search_page(session, day, len(rows) + 1)
        total = _total(page)
        found = [_listed(link) for link in page.tree.xpath("//div[@id='searchResults']/a[@class='resultMore']")]
        if not found:
            break
        rows += found
    forms.expect_all(f"{SEARCH_URL} on {day}", len(rows), total)
    return rows


def _counts(page: Page) -> list[str]:
    """What "Results 1 - 54 of 54" prints: the first row shown, the last and the total."""
    headers = page.tree.xpath("//div[@id='searchResultsHeader']")
    return [words(number).replace(",", "") for number in headers[0].findall("strong")] if headers else []


def _expect_search(page: Page, form: Mapping[str, str]) -> None:
    echoed = page.tree.xpath("//input[@type='hidden'][@name='startDate']/@value")
    if form["startDate"] not in echoed or _counts(page)[:1] != [form["startrow"]]:
        msg = f"{page.url}: asked for {form['startDate']} from row {form['startrow']} and was shown another page"
        raise WrongPageError(msg)


def _total(page: Page) -> int:
    counts = _counts(page)
    if len(counts) != len(("first", "last", "total")) or not counts[-1].isdigit():
        msg = f"{page.url}: the search doesn't say how many it found"
        raise SourceError(msg)
    return int(counts[-1])


def _printed_above(kind: HtmlElement) -> list[str]:
    """The lines of a list entry above its type: all since the entry before."""
    printed = []
    for element in kind.itersiblings(preceding=True):
        printed.append((element.tail or "").strip())
        if element.tag != "br":
            break
    return [line for line in reversed(printed) if line]


def _listed(link: HtmlElement) -> Row:
    """A row of the list: the name, a line break, then the street and the town, which a mobile unit may lack."""
    kind = link.getprevious()
    printed = _printed_above(kind)
    if not printed:
        msg = "Tulsa: a listed place without a name"
        raise SourceError(msg)
    name = " ".join(printed[0].split())
    address = [line.strip() for part in printed[1:] for line in part.splitlines()]
    town = CITY_LINE.match(address[-1]) if address else None
    return {
        "Place": _numbers(link)["facilityID"],
        "Name": name,
        "Street": " ".join(address[:-1] if town else address),
        "City": town[1] if town else "",
        "Zip": town[2] if town else "",
        "Type": words(kind).removeprefix(TYPE_LABEL).strip(),
    }


def _fetch_place(session: Session, place: str, day: date, since: date) -> None:
    """The place's page is asked for once for each last day it was listed on, and each inspection only once."""
    url = _address("doViewAll", facilityID=place)

    def ask() -> list[Row]:
        return _history(session.ask(url, None, lambda shown: _expect_place(shown, place)))

    def shown(rows: list[Row]) -> bool:
        return day.isoformat() in {row["Date"] for row in rows}

    name = f"{PLACES}-{place}-{day}.json"
    for listed in forms.once_shown(session.saver, name, url, ask, shown):
        if listed["Date"] >= since.isoformat():
            _fetch_inspection(session, place, listed)


def _history(page: Page) -> list[Row]:
    """The place's inspections; some places the search lists have a page that says there are none."""
    links = page.tree.xpath("//div[@id='inspectionHistory']//li/a")
    if not links and NONE_LISTED not in words(page.one("//div[@id='searchResults']")):
        msg = f"{page.url}: neither inspections nor word that there are none"
        raise SourceError(msg)
    return [_past(link) for link in links]


def _past(link: HtmlElement) -> Row:
    asked = _numbers(link)
    day = words(link).removeprefix(DATE_LABEL).strip()
    return {"Inspection": asked["inspectionID"], "Place": asked["facilityID"], "Date": us_day({"Date": day}, "Date")}


def _expect_place(page: Page, place: str) -> None:
    shown = {row["Place"] for row in _history(page)}
    if shown - {place}:
        msg = f"asked for place {place} and was shown {shown}"
        raise WrongPageError(msg)


def _fetch_inspection(session: Session, place: str, listed: Row) -> None:
    number = listed["Inspection"]
    url = _address("doViewInspection", inspectionID=number, facilityID=place)

    def ask() -> list[Row]:
        page = session.ask(url, None, lambda shown: _expect_inspection(shown, listed))
        return [_inspection(page, listed)]

    forms.once(session.saver, f"{INSPECTIONS}-{number}.json", url, ask)


def _facts(page: Page) -> dict[str, HtmlElement]:
    """The page's table of details: each value cell under its label."""
    rows = page.one("//div[@id='inspectionInfo']").iter("tr")
    return {words(row[0]): row[1] for row in rows if len(row) == len(("label", "value"))}


def _fact(page: Page, facts: Mapping[str, HtmlElement], label: str) -> HtmlElement:
    if label not in facts:
        msg = f"{page.url}: the page has no {label!r}"
        raise SourceError(msg)
    return facts[label]


def _expect_inspection(page: Page, listed: Row) -> None:
    reports = page.tree.xpath("//div[@id='inspectionMenu']//a[contains(@href, 'inspectionID=')]/@href")
    numbers = [number for report in reports for number in parse_qs(urlsplit(report).query).get("inspectionID", [])]
    facts = _facts(page)
    printed = words(_fact(page, facts, DATE_LABEL))
    shown = datetime.strptime(printed, LONG_DATE).date()  # noqa: DTZ007 - a day, no time
    if numbers != [listed["Inspection"]] or shown.isoformat() != listed["Date"]:
        msg = f"asked for inspection {listed['Inspection']} of {listed['Date']} and was shown another page"
        raise WrongPageError(msg)


def _inspection(page: Page, listed: Row) -> Row:
    """What the page says of one inspection, without the inspector's closing words, name, phone and email."""
    facts = _facts(page)
    return {
        **listed,
        "Purpose": words(_fact(page, facts, PURPOSE_LABEL)),
        "Result": words(_fact(page, facts, "Inspection Result:")),
        "Actions": "; ".join(lines(_fact(page, facts, "Actions Taken:"))),
        "Findings": _cited(page),
    }


def _cited(page: Page) -> list[Row]:
    """Each violation in the page's three groups."""
    headings = page.tree.xpath("//div[@id='inspectionViolations']/div[@id='violationTypes']")
    if len(headings) != GROUPS:
        msg = f"{page.url}: {len(headings)} groups of violations, not {GROUPS}"
        raise SourceError(msg)
    return [finding for heading in headings for finding in _group(page, heading)]


def _group(page: Page, heading: HtmlElement) -> list[Row]:
    listed = heading.getnext()
    items = [] if listed is None else listed.findall("li")
    if not items and (listed is None or "No violations exist" not in words(listed)):
        msg = f"{page.url}: {words(heading)!r} shows neither violations nor word that there are none"
        raise SourceError(msg)
    serious = words(heading).startswith(SERIOUS_GROUP)
    return [{**_violation(item), "Serious": serious} for item in items]


def _violation(item: HtmlElement) -> Row:
    """The item's number, the rule, and all that follows the note's heading."""
    rule, heading = item.find("a"), item.find("strong")
    if rule is None:
        msg = "Tulsa: a violation without its rule"
        raise SourceError(msg)
    after = [] if heading is None or words(heading) != NOTE_HEADING else list(heading.itersiblings())
    note = "" if not after else (heading.tail or "") + "".join(f"{e.text_content()} {e.tail or ''}" for e in after)
    return {"Code": item.get("value", ""), "Text": words(rule), "Note": redact(" ".join(note.split()))}


def _result(row: Row) -> str:
    """The action the department took, as when a place closed; otherwise its result."""
    action = ACTION.search(row["Actions"])
    return action[1].strip() if action else text(row, "Result") or NO_RESULT


def _visit(row: Row, place: Row) -> Visit:
    return Visit(
        id=row["Inspection"],
        place_id=row["Place"],
        name=text(place, "Name"),
        address=text(place, "Street"),
        city=text(place, "City"),
        zip=text(place, "Zip"),
        date=row["Date"],
        order=row["Inspection"],
        kind=text(row, "Purpose"),
        result=_result(row),
        link=_address("doViewInspection", inspectionID=row["Inspection"], facilityID=row["Place"]),
        findings=tuple(
            Finding(finding["Text"], finding["Code"], finding["Note"], finding["Serious"])
            for finding in row["Findings"]
        ),
    )


AGENCY = Agency(
    id="tulsa",
    name="Tulsa Health Department",
    area="Tulsa County, Oklahoma",
    state="OK",
    page_url=SEARCH_URL,
    statuses=STATUSES,
    undefined=("Compliant", "Non-Compliant"),
    fetch=fetch,
    read=read,
    caution=(
        "Inspections appear about two weeks after they are made. A compliant one may still list violations. A place is "
        "shown closed when the department recorded a voluntary closure; it may have reopened soon after. Only places typed as food are "
        "kept, so hotels, pools, child and elder care, and cannabis and CBD businesses are left out."
    ),
)
