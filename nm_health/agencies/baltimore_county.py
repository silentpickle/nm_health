# Copyright (c) 2026 nm_health contributors
"""Baltimore County, Maryland: closures of the last year and when each place reopened, nothing else."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, local_day, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, Doors, Meaning, State, status_table

LAYER = "https://bcgisapps.baltimorecountymd.gov/arcgis/rest/services/RestaurantClosure/MapServer/1"
FILE = "closures"
TIME_ZONE = "America/New_York"
SHUT, REOPENED = "Closed", "Reopened"
EVENTS = {SHUT: "DATE_CLOSED", REOPENED: "DATE_REOPENED"}
STATUSES = status_table({SHUT: CLOSED, REOPENED: Meaning(State.NO_GRADE, Doors.OPEN)})


def fetch(saver: Saver, _since: date) -> None:
    """Save every closure the county has up."""
    columns = "FACILITY_ID,FACILITY_NAME,FACILITY_ADDRESS,DATE_CLOSED,DATE_REOPENED,CRITICAL_VIOLATIONS"
    save_arcgis(saver, LAYER, FILE, columns=columns)


def read(folder: Path) -> Iterator[Visit]:
    """A closure, and a reopening once there is one."""
    events = ((row, event, column) for row in saved_rows(folder, FILE) for event, column in EVENTS.items())
    yield from (_visit(row, event, column) for row, event, column in events if row[column])


def _visit(row: Row, event: str, column: str) -> Visit:
    place = text(row, "FACILITY_ID")
    address, city, post = (part.strip() for part in text(row, "FACILITY_ADDRESS").rsplit(",", 2))
    why = text(row, "CRITICAL_VIOLATIONS").strip("* ").capitalize()
    return Visit(
        id=f"{place}/{row[column]}/{event}",
        place_id=place,
        name=text(row, "FACILITY_NAME"),
        address=address,
        city=city.title(),
        zip=post,
        date=local_day(row, column, TIME_ZONE),
        order=str(row[column]),
        result=event,
        link=f"{LAYER}/query?where=FACILITY_ID=%27{place}%27&outFields=*&f=html",
        findings=(Finding(why, serious=True),) if event == SHUT else (),
    )


AGENCY = Agency(
    id="baltimore-county",
    name="Baltimore County Department of Health",
    area="Baltimore County, Maryland",
    state="MD",
    page_url="https://www.baltimorecountymd.gov/departments/health",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The county publishes only closures and reopenings. A place not listed here had none.",
)
