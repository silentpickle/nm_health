# Copyright (c) 2026 nm_health contributors
"""Long Beach, California: the city's page of closures in the last 12 months and when each place reopened."""

import json
from collections.abc import Iterator
from datetime import date, datetime
from pathlib import Path

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, slugged
from nm_health.agencies.forms import Page, WrongPageError, lines, words
from nm_health.agencies.record import Agency, Finding, Visit, always
from nm_health.statuses import CLOSED, Doors, Meaning, State, status_table

URL = "https://www.longbeach.gov/health/inspections-and-reporting/inspections/restaurant-closures/"
FILE = "closures"
HEADINGS = ("Restaurant", "Date Closed", "Date Reopened", "Reason for Closure")
PRINTED_DATE = "%m/%d/%y"
SHUT, REOPENED = "Closed", "Reopened"
# The page: a place stays closed until an inspector has verified that what closed it is corrected.
STATUSES = status_table({SHUT: CLOSED, REOPENED: Meaning(State.NO_GRADE, Doors.OPEN)})


def fetch(saver: Saver, _since: date) -> None:
    """Save the page's one table."""
    page = forms.Session(saver, saver.user_agent, Page).ask(URL, check=_expect_table)
    saver.keep(json.dumps(_closures(page)).encode(), f"{FILE}-all.json", URL)


def _expect_table(page: Page) -> None:
    headings = [tuple(map(words, table.xpath("(.//tr)[1]/*"))) for table in page.tree.xpath("//table")]
    if headings != [HEADINGS]:
        msg = f"{URL}: the page's tables are now headed {headings}"
        raise WrongPageError(msg)


def _closures(page: Page) -> list[Row]:
    rows = [row.findall("td") for row in page.tree.xpath("(//table//tr)[position() > 1]")]
    return [_closure(cells) for cells in rows if any(map(words, cells))]  # the last row is blank


def _closure(cells: list[HtmlElement]) -> Row:
    if len(cells) != len(HEADINGS) or not words(cells[0]):
        msg = f"{URL}: a line that isn't a closure: {[words(cell) for cell in cells]}"
        raise SourceError(msg)
    place, shut, reopened, why = cells
    *name, address = lines(place) if len(lines(place)) > 1 else [words(place), ""]
    days = {SHUT: _day(words(shut)), REOPENED: _day(words(reopened)) if words(reopened) else ""}
    if days[REOPENED] and days[REOPENED] < days[SHUT]:
        msg = f"{URL}: {words(place)!r} reopened before it closed"
        raise SourceError(msg)
    return {"Name": " ".join(name), "Address": address, "Why": words(why), **days}


def _day(printed: str) -> str:
    return datetime.strptime(printed, PRINTED_DATE).date().isoformat()  # noqa: DTZ007 - a calendar day


def read(folder: Path) -> Iterator[Visit]:
    """A closure, and a reopening once there is one."""
    for row in saved_rows(folder, FILE):
        yield from (_visit(row, event) for event in (SHUT, REOPENED) if row[event])


def _visit(row: Row, event: str) -> Visit:
    place = slugged(row["Name"], row["Address"])
    return Visit(
        id=f"{place}/{row[SHUT]}/{event}",
        place_id=place,
        name=row["Name"],
        address=row["Address"],
        city="Long Beach",
        date=row[event],
        order=str(int(event == REOPENED)),
        result=event,
        link=URL,
        findings=(Finding(row["Why"], serious=True),) if event == SHUT else (),
    )


AGENCY = Agency(
    id="long-beach",
    name="Long Beach Department of Health and Human Services",
    area="Long Beach, California",
    state="CA",
    page_url=URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    rolls_off=always,
    caution=(
        "The city lists only closures and reopenings, so a place that isn't here had none listed. A closure with no "
        "reopening may still stand, or the city may not have added the date."
    ),
)
