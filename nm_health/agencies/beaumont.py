# Copyright (c) 2026 nm_health contributors
"""Beaumont, Texas: a grade, a score and a report for each inspection."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, local_day, number, save_arcgis, saved_rows, slugged, text
from nm_health.agencies.record import Agency, Visit, always
from nm_health.statuses import CLOSED, GOOD, Doors, Meaning, State, status_table

LAYER = "https://gis.beaumonttexas.gov/arcgis/rest/services/FoodEstablishmentInspections/MapServer/0"
FILE = "inspections"
COLUMNS = "CASE_NUMBER,CASE_NAME,INSPECTION_RESULT,INSPECTION_DATE,INSPECTION_SCORE,InspectionReport"
TIME_ZONE = "America/Chicago"
STATUSES = status_table(
    {
        "Grade A": GOOD,
        "Grade B": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "Grade C": Meaning(State.FAILING, Doors.UNKNOWN),
        "Closure": CLOSED,
    }
)
WORDS = {"GRADEA": "Grade A", "GRADEB": "Grade B", "GRADEC": "Grade C", "CLOSURE": "Closure"}


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date."""
    save_arcgis(saver, LAYER, FILE, columns=COLUMNS, where=f"INSPECTION_DATE >= DATE '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per case; a row is repeated for each copy of its report."""
    for rows in groups(saved_rows(folder, FILE), "CASE_NUMBER", "INSPECTION_DATE").values():
        yield _visit(rows[0])


def _visit(row: Row) -> Visit:
    name, point, word = text(row, "CASE_NAME"), row.get("geometry") or {}, text(row, "INSPECTION_RESULT")
    lat, lng = number(point, "y"), number(point, "x")
    spot = f"{lat:.3f} {lng:.3f}" if lat and lng else ""
    return Visit(
        id=f"{text(row, 'CASE_NUMBER')}/{row['INSPECTION_DATE']}",
        place_id=slugged(name, spot),  # no place number or address: branches are told apart by the map point
        name=name,
        address="",
        city="Beaumont",
        lat=lat,
        lng=lng,
        date=local_day(row, "INSPECTION_DATE", TIME_ZONE),
        order=str(row["INSPECTION_DATE"]),
        result=WORDS.get(word, word),
        score=text(row, "INSPECTION_SCORE"),
        link=text(row, "InspectionReport").replace("\\", "/"),
    )


AGENCY = Agency(
    id="beaumont",
    name="City of Beaumont Environmental Health",
    area="Beaumont, Texas",
    state="TX",
    page_url="https://www.beaumonttexas.gov/",
    statuses=STATUSES,
    undefined=("Grade A", "Grade B", "Grade C"),
    fetch=fetch,
    read=read,
    rolls_off=always,  # a new case takes the older one's place in the layer
    caution="The city's data gives no address or place number, so places are matched by name and map point.",
)
