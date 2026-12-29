# Copyright (c) 2026 nm_health contributors
"""Minneapolis: one row per violation, with the inspector's comments and a score but no result."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, local_day, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import NO_GRADE, status_table

LAYER = "https://services.arcgis.com/afSMGVsC7QlRK1kZ/arcgis/rest/services/Food_Inspections/FeatureServer/0"
FILE = "violations"
TIME_ZONE = "America/Chicago"
COLUMNS = (
    "HealthFacilityIDNumber,BusinessName,FullAddress,ZipCode,InspectionType,InspectionResult,DateOfInspection,"
    "InspectionIDNumber,FoodCodeText,InspectorComments,ViolationPriority,FoodCodeItem,InspectionScore,"
    "Latitude,Longitude"
)
STATUSES = status_table({"Complete": NO_GRADE})


def fetch(saver: Saver, since: date) -> None:
    """Save violations of inspections since the date."""
    save_arcgis(saver, LAYER, FILE, columns=COLUMNS, where=f"DateOfInspection >= DATE '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection number."""
    for rows in groups(saved_rows(folder, FILE), "InspectionIDNumber").values():
        yield _visit(rows)


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    inspection = text(row, "InspectionIDNumber")
    return Visit(
        id=inspection,
        place_id=text(row, "HealthFacilityIDNumber"),
        name=text(row, "BusinessName"),
        address=text(row, "FullAddress"),
        city="Minneapolis",
        zip=text(row, "ZipCode"),
        lat=number(row, "Latitude"),
        lng=number(row, "Longitude"),
        date=local_day(row, "DateOfInspection", TIME_ZONE),
        order=inspection,
        kind=text(row, "InspectionType"),
        result=text(row, "InspectionResult"),
        score=text(row, "InspectionScore"),
        link=f"{LAYER}/query?where=InspectionIDNumber={inspection}&outFields=*&f=html",
        findings=tuple(_finding(r) for r in rows if text(r, "FoodCodeText")),
    )


def _finding(row: Row) -> Finding:
    serious = text(row, "ViolationPriority") == "Priority1"
    return Finding(text(row, "FoodCodeText"), text(row, "FoodCodeItem"), text(row, "InspectorComments"), serious)


AGENCY = Agency(
    id="minneapolis",
    name="Minneapolis Health Department",
    area="Minneapolis, Minnesota",
    state="MN",
    page_url="https://opendata.minneapolismn.gov/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The city gives a score and violations, but no pass, fail or closure.",
)
