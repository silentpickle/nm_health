# Copyright (c) 2026 nm_health contributors
"""Mississippi: the state's own list of every inspection and its letter grade, fetched a week at a time."""

import gzip
import urllib.parse
from collections.abc import Iterator
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, SourceError, text, us_day
from nm_health.agencies.record import Agency, Visit
from nm_health.feed import today_utc
from nm_health.statuses import FAILING, GOOD, NO_GRADE, status_table

SITE = "https://apps.msdh.ms.gov/food"
FILE = "week"
WEEK = timedelta(days=7)
US_DATE = "%m/%d/%Y"
COLUMNS = ("details", "name", "district", "city", "street", "date", "grade", "type")
ENCODING = "cp1252"  # what the server says it sends
PLACE = "PimsID="  # in each row's link to the place's own page
NO_RESULT = "No grade given"
# https://msdh.ms.gov/safe-food-water-and-housing/food-safety/inspection-preparation: B is critical violations fixed
# during the visit; C is some left, or repeated, with ten days to fix them before the state moves to suspend the permit.
STATUSES = status_table({"A": GOOD, "B": GOOD, "C": FAILING, "X": NO_GRADE, NO_RESULT: NO_GRADE})


class _Table(HTMLParser):
    """The list's rows: each cell's words, and the place's number from its link."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self.places: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.rows.append([])
            self.places.append("")
        elif tag == "td" and self.rows:
            self.rows[-1].append("")
        elif tag == "a" and self.rows:
            self.places[-1] = (dict(attrs).get("href") or "").partition(PLACE)[2]

    def handle_data(self, data: str) -> None:
        if self.rows and self.rows[-1]:
            self.rows[-1][-1] += data


def fetch(saver: Saver, since: date) -> None:
    """Save the state's list for each week from the date to today."""
    first, today = since, today_utc().date()
    while first <= today:
        last = first + WEEK - timedelta(days=1)
        dates = {"Start_Date": first.strftime(US_DATE), "End_date": last.strftime(US_DATE), "s_ShowToPublic": "Y"}
        saver.get(f"{SITE}/FacilityListingDates.aspx?{urllib.parse.urlencode(dates)}", f"{FILE}-{first}.html")
        first += WEEK


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row of every saved week."""
    for path in sorted(folder.glob(f"{FILE}-*.html.gz")):
        yield from map(_visit, _rows(gzip.decompress(path.read_bytes()).decode(ENCODING, "replace"), path.name))


def _rows(page: str, name: str) -> list[Row]:
    table = _Table()
    table.feed(page)
    found = [(place, cells) for place, cells in zip(table.places, table.rows, strict=True) if place.isdigit()]
    if any(len(cells) != len(COLUMNS) for _, cells in found):
        msg = f"{name}: a row doesn't have {len(COLUMNS)} cells"
        raise SourceError(msg)
    return [{"place": place, **dict(zip(COLUMNS, cells, strict=True))} for place, cells in found]


def _visit(row: Row) -> Visit:
    place, on, grade = text(row, "place"), us_day(row, "date"), text(row, "grade") or NO_RESULT
    return Visit(
        id=f"{place}/{on}/{grade}",
        place_id=place,
        name=text(row, "name"),
        address=text(row, "street"),
        city=text(row, "city").title(),
        date=on,
        kind=text(row, "type"),
        result=grade,
        link=f"{SITE}/FacilityRecord.aspx?{PLACE}{place}",
    )


AGENCY = Agency(
    id="mississippi",
    name="Mississippi State Department of Health",
    area="Mississippi",
    state="MS",
    page_url=f"{SITE}/default.aspx",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "A C is also given for repeated violations. The state doesn't explain X, seen mostly at food plants, and its "
        "list has no violations or closures."
    ),
)
