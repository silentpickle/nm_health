# Copyright (c) 2026 nm_health contributors
"""Southern Nevada Health District (Las Vegas): a nightly zip of semicolon-separated tables."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, number, saved_zip_member, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FAILING, FIXES_OWED, GOOD, NO_GRADE, status_table

# robots.txt bars addresses with a query string, so this may be a cached copy some days old.
DOWNLOAD = "https://www.southernnevadahealthdistrict.org/restaurants/download/restaurants.zip"
FILE = "restaurants.zip"
SEPARATOR = ";"
PLACES, INSPECTIONS, VIOLATIONS, KINDS = (
    f"restaurant_{table}.csv" for table in ("establishments", "inspections", "violations", "inspection_types")
)
# B and C places must earn an A at a re-inspection; 41 demerits or an imminent hazard closes a place.
STATUSES = status_table(
    {
        '"A" Grade': GOOD,
        '"B" Downgrade': FIXES_OWED,
        '"C" Downgrade': FAILING,
        "Closed with Fees": CLOSED,
        "Closed without Fees": CLOSED,
        "No Further Action": NO_GRADE,
    }
)


def fetch(saver: Saver, _since: date) -> None:
    """Save the district's zip."""
    saver.get(DOWNLOAD, FILE)


def _table(folder: Path, member: str) -> Iterator[Row]:
    """Rows of one table. Cells are never quoted, so a text holding a semicolon breaks its row.

    A description is the last column and can be put back together; any other broken row is left out.
    """
    header, *lines = saved_zip_member(folder, FILE, member).splitlines()
    columns = header.rstrip(SEPARATOR).split(SEPARATOR)
    most = len(columns) - 1 if columns[-1].endswith("description") else -1
    for line in lines:
        cells = line.removesuffix(SEPARATOR).split(SEPARATOR, most)
        if len(cells) == len(columns):
            yield dict(zip(columns, cells, strict=True))


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection of a place the download names."""
    places = {text(row, "permit_number"): row for row in _table(folder, PLACES)}
    rules = {
        text(row, "violation_id"): Finding(text(row, "violation_description"), text(row, "violation_code"))
        for row in _table(folder, VIOLATIONS)
    }
    kinds = {text(row, "inspection_type_id"): text(row, "inspection_type") for row in _table(folder, KINDS)}
    for row in _table(folder, INSPECTIONS):
        place = places.get(text(row, "permit_number"))
        cited = (rules[code] for code in text(row, "violations").split(",") if code in rules)
        if place:
            yield _visit(row, place, kinds, tuple(cited))


def _visit(row: Row, place: Row, kinds: dict[str, str], findings: tuple[Finding, ...]) -> Visit:
    return Visit(
        id=text(row, "serial_number"),
        place_id=text(row, "permit_number"),
        name=text(place, "restaurant_name"),
        address=text(place, "address"),
        city=text(place, "city_name"),
        zip=text(place, "zip_code"),
        lat=number(place, "latitude"),
        lng=number(place, "longitude"),
        date=day(row, "inspection_date"),
        order=text(row, "inspection_time"),
        kind=kinds.get(text(row, "inspection_type_id"), ""),
        result=text(row, "inspection_result"),
        score=text(row, "inspection_demerits"),
        link=AGENCY.page_url,
        findings=findings,
    )


AGENCY = Agency(
    id="southern-nevada",
    name="Southern Nevada Health District",
    area="Clark County, Nevada (Las Vegas)",
    state="NV",
    page_url="https://www.southernnevadahealthdistrict.org/permits-and-regulations/restaurant-inspections/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The score counts demerits, so higher is worse. The download can be some weeks old.",
)
