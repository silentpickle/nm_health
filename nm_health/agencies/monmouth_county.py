# Copyright (c) 2026 nm_health contributors
"""Monmouth County, New Jersey: each place's latest result, town by town.

The county gives no place number, so a place is known by name, address and town; an inspection by its report's number.
The violations are only in that report, a PDF that isn't read.
"""

import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from functools import partial
from pathlib import Path

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, slugged, text, us_day
from nm_health.agencies.forms import Form, Page, WrongPageError, words
from nm_health.agencies.record import Agency, Visit, always
from nm_health.agencies.tyler_facilities import NEW_JERSEY
from nm_health.feed import today_utc
from nm_health.statuses import NO_GRADE, status_table

BASE_URL = "https://mcapps.co.monmouth.nj.us/HealthDept/"
SEARCH_URL = f"{BASE_URL}RestaurantInspection.aspx"
PAUSE_SECONDS = 2.0
FIELD = "ctl00$ContentPlaceHolder1$RestaurantGrid1$"
TOWN_FIELD = f"{FIELD}MunicipalityID"
TOWNS = f"//select[@name='{TOWN_FIELD}']/option[number(@value) > 0]"
LINES = "//table[@class='table']//tr"
NOTHING = "//p[normalize-space()='No results found.']"
LINES_EACH = 3  # name and address; result and date; the report's link
CELLS_EACH = 3  # a blank, then the two that are printed
FILES = "town"
INCOMPLETE = "Incomplete"
# New Jersey's three words; the county doesn't say what its "Incomplete" means.
STATUSES = {**NEW_JERSEY, **status_table({INCOMPLETE: NO_GRADE})}


def fetch(saver: Saver, since: date) -> None:
    """Save every town's places whose latest inspection is since then."""
    session = forms.Session(replace(saver, pause_seconds=PAUSE_SECONDS), saver.user_agent, Page)
    today = today_utc().date()
    blank = session.ask(SEARCH_URL, check=_expect_search)
    towns = {option.get("value"): words(option) for option in blank.tree.xpath(TOWNS)}
    for number, town in towns.items():
        name = f"{FILES}-{number}-{today}.json"
        forms.once(saver, name, SEARCH_URL, partial(_town, session, blank, number, town, since))


def _expect_search(page: Page) -> None:
    if not page.tree.xpath(TOWNS):
        msg = f"{page.url}: not the search page"
        raise WrongPageError(msg)


def _town(session: forms.Session[Page], blank: Page, number: str, town: str, since: date) -> list[Row]:
    form = {**blank.filled(), f"{FIELD}EstablishmentName": "", TOWN_FIELD: number, f"{FIELD}SearchBtn": "Search"}
    page = session.ask(SEARCH_URL, form, partial(_expect_town, form=form))
    rows = _listed(page, town)
    for row in rows:
        if not row["Report"]:
            sys.stderr.write(f"monmouth county: {town}: {row['Name']} has no report number; left out\n")
    return [row for row in rows if row["Report"] and us_day(row, "Date") >= since.isoformat()]


def _expect_town(page: Page, form: Form) -> None:
    _expect_search(page)
    if page.filled().get(TOWN_FIELD) != form[TOWN_FIELD]:
        msg = f"{page.url}: asked for town {form[TOWN_FIELD]} and was shown another"
        raise WrongPageError(msg)


def _listed(page: Page, town: str) -> list[Row]:
    """The town's table: its heading, then three lines to a place."""
    printed = page.tree.xpath(LINES)
    if not printed:
        if page.tree.xpath(NOTHING):
            return []
        msg = f"{SEARCH_URL}: {town} has no table and doesn't say it found nothing"
        raise SourceError(msg)
    heading, lines = printed[0], printed[1:]
    if words(heading).casefold() != town.casefold() or len(lines) % LINES_EACH:
        msg = f"{SEARCH_URL}: {town}'s table isn't {LINES_EACH} lines to a place"
        raise SourceError(msg)
    return [_place(lines[at : at + LINES_EACH], town) for at in range(0, len(lines), LINES_EACH)]


def _place(lines: list[HtmlElement], town: str) -> Row:
    named, judged, linked = lines
    first, second = named.findall("td"), judged.findall("td")
    ends = linked.xpath("./td[@class='InspBottomLine']")
    if not (len(first) == len(second) == CELLS_EACH and ends and named.xpath(".//strong")):
        msg = f"{SEARCH_URL}: {town} has a place that isn't laid out as expected: {words(named)!r}"
        raise SourceError(msg)
    links = [link.get("href") for link in linked.xpath(".//a")]
    return {
        "Report": _report(links),
        "Name": words(first[1]),
        "Address": words(first[2]),
        "Town": town,
        "Result": words(second[1]),
        "Date": words(second[2]),
    }


def _report(links: list[str]) -> str:
    """'SansReports/415/report.pdf' -> '415'; "" without one such link."""
    parts = links[0].split("/") if len(links) == 1 else []
    return parts[1] if len(parts) == len(("SansReports", "number", "file")) and parts[1].isdigit() else ""


def read(folder: Path) -> Iterator[Visit]:
    """One visit per report, however often the list repeats it."""
    reports: dict[str, list[Row]] = {}
    for row in saved_rows(folder, FILES):
        reports.setdefault(row["Report"], []).append(row)
    for number, rows in reports.items():
        said = {text(row, "Result") for row in rows}
        judged = said - {INCOMPLETE}
        if len(judged) > 1:
            sys.stderr.write(f"monmouth county: report {number} is listed as {sorted(judged)}; left out\n")
            continue
        yield _visit(number, rows[0], next(iter(judged), INCOMPLETE))


def _visit(number: str, row: Row, result: str) -> Visit:
    name, address, town = text(row, "Name"), text(row, "Address"), text(row, "Town")
    return Visit(
        id=number,
        place_id=slugged(name, address, town),
        name=name,
        address=address,
        city=town,
        date=us_day(row, "Date"),
        result=result,
        link=f"{BASE_URL}SansReports/{number}/report.pdf",
    )


AGENCY = Agency(
    id="monmouth-county",
    name="Monmouth County Office of Public Health",
    area="Monmouth County, New Jersey; towns with their own health department aren't included",
    state="NJ",
    page_url=SEARCH_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    rolls_off=always,
    caution=(
        "The county lists only each place's latest inspection, and its violations are in the linked report, not here. "
        'It doesn\'t say what "Incomplete" means. "Unsatisfactory" means the place is asked to stop operating; the '
        "list doesn't say whether it did."
    ),
)
