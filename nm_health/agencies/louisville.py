# Copyright (c) 2026 nm_health contributors
"""Louisville, Kentucky: a score and sometimes a grade for each inspection, no violations."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Visit
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

LAYER = "https://services1.arcgis.com/79kfd2K6fskCAkyg/arcgis/rest/services/FoodServiceData/FeatureServer/0"
FILE = "inspections"
COLUMNS = "EstablishmentID,InspectionID,Ins_TypeDesc,EstablishmentName,Address,City,Zip,InspectionDate,score,Grade"
NOT_GRADED = "Not graded"
STATUSES = status_table(
    {
        "A": GOOD,
        "B": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "C": Meaning(State.FAILING, Doors.UNKNOWN),
        NOT_GRADED: NO_GRADE,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date (the city keeps the date as text)."""
    save_arcgis(saver, LAYER, FILE, columns=COLUMNS, where=f"InspectionDate >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    yield from map(_visit, saved_rows(folder, FILE))


def _visit(row: Row) -> Visit:
    inspection = text(row, "InspectionID")
    return Visit(
        id=inspection,
        place_id=text(row, "EstablishmentID"),
        name=text(row, "EstablishmentName"),
        address=text(row, "Address"),
        city=text(row, "City").title(),
        zip=text(row, "Zip"),
        date=day(row, "InspectionDate"),
        order=inspection,
        kind=text(row, "Ins_TypeDesc").capitalize(),
        result=text(row, "Grade") or NOT_GRADED,
        score=text(row, "score"),
        link=f"{LAYER}/query?where=InspectionID={inspection}&outFields=*&f=html",
    )


AGENCY = Agency(
    id="louisville",
    name="Louisville Metro Department of Public Health and Wellness",
    area="Louisville and Jefferson County, Kentucky",
    state="KY",
    page_url="https://catalog.data.gov/dataset/louisville-metro-ky-inspection-results-food-service-establishments",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The city's data does not mark closures.",
)
