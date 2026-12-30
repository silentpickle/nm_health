# Copyright (c) 2026 nm_health contributors
"""Austin, Texas: a score for each inspection, no violations."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Visit
from nm_health.statuses import GOOD, Doors, Meaning, State, status_table

RESOURCE = "https://data.austintexas.gov/resource/ecmv-9xxi.json"
FILE = "inspections"
COLUMNS = (
    "inspectionid,facility_id,restaurant_name,address,zip_code,inspection_date,process_description,score,"
    "inspectionscorecategory,lat,lng"
)
STATUSES = status_table(
    {
        "90+ (Green)": GOOD,
        "70-89 (Yellow)": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "Under 70 (Red)": Meaning(State.FAILING, Doors.UNKNOWN),
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    yield from map(_visit, saved_rows(folder, FILE))


def _visit(row: Row) -> Visit:
    inspection = text(row, "inspectionid")
    street, _, _ = text(row, "address").partition(" Austin, TX")
    return Visit(
        id=inspection,
        place_id=text(row, "facility_id"),
        name=text(row, "restaurant_name"),
        address=street,
        city="Austin",
        zip=text(row, "zip_code"),
        lat=number(row, "lat"),
        lng=number(row, "lng"),
        date=day(row, "inspection_date"),
        order=inspection,
        kind=text(row, "process_description"),
        result=text(row, "inspectionscorecategory"),
        score=text(row, "score").removesuffix(".000000"),
        link=f"{RESOURCE}?inspectionid={inspection}",
    )


AGENCY = Agency(
    id="austin",
    name="Austin Public Health",
    area="Austin and Travis County, Texas",
    state="TX",
    page_url="https://data.austintexas.gov/d/ecmv-9xxi",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="Scores only: the city's data does not list violations or closures.",
)
