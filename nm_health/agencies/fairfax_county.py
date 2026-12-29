# Copyright (c) 2026 nm_health contributors
"""Fairfax County, Virginia: a result for each inspection, no violations."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, local_day, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Visit
from nm_health.statuses import CLOSED, GOOD, Doors, Meaning, State, status_table

SERVICE = "https://www.fairfaxcounty.gov/gispub2/rest/services/Health/PermittedFoodEstablishments/FeatureServer"
# The report links the county gives lead to an error page, so each inspection links to its record in the data.
RECORD = SERVICE + "/1/query?where=INSPECTIONID=%27{}%27&outFields=*&f=pjson"
PLACES, INSPECTIONS = "places", "inspections"
TIME_ZONE = "America/New_York"
STATUSES = status_table(
    {
        "Passed": GOOD,
        "Partial Pass": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "Failed": Meaning(State.FAILING, Doors.UNKNOWN),
        "Failed - Self Closed": CLOSED,  # the place shut itself; the county's word says so on the page
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save every permitted place and the inspections since the date."""
    places = "RECORDID,PERMIT_ADDRESS,PERMIT_CITY,PERMIT_ZIP"
    save_arcgis(saver, f"{SERVICE}/0", PLACES, columns=places)
    columns = "INSPECTIONID,RECORDID,INSPECTIONDATE,INSPECTIONRESULT,ESTABLISHMENT_NAME"
    save_arcgis(saver, f"{SERVICE}/1", INSPECTIONS, columns=columns, where=f"INSPECTIONDATE >= DATE '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row; a place whose permit has ended has no address."""
    places = {text(row, "RECORDID"): row for row in saved_rows(folder, PLACES)}
    for row in saved_rows(folder, INSPECTIONS):
        yield _visit(row, places.get(text(row, "RECORDID"), {}))


def _visit(row: Row, place: Row) -> Visit:
    point = place.get("geometry") or {}
    return Visit(
        id=text(row, "INSPECTIONID"),
        place_id=text(row, "RECORDID"),
        name=text(row, "ESTABLISHMENT_NAME"),
        address=text(place, "PERMIT_ADDRESS"),
        city=text(place, "PERMIT_CITY").title(),
        zip=text(place, "PERMIT_ZIP"),
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=local_day(row, "INSPECTIONDATE", TIME_ZONE),
        order=str(row["INSPECTIONDATE"]),
        result=text(row, "INSPECTIONRESULT"),
        link=RECORD.format(text(row, "INSPECTIONID")),
    )


AGENCY = Agency(
    id="fairfax-county",
    name="Fairfax County Health Department",
    area="Fairfax County, Virginia",
    state="VA",
    page_url="https://www.fairfaxcounty.gov/health/food/inspections",
    statuses=STATUSES,
    undefined=("Passed", "Partial Pass", "Failed"),
    fetch=fetch,
    read=read,
    caution="The county defines none of its result words in the data. Self Closed means the place shut itself.",
)
