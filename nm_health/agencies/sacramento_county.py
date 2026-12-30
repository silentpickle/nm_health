# Copyright (c) 2026 nm_health contributors
"""Sacramento County, California: one row per inspection, with a link to its report."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, epoch_day, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, NO_GRADE, Doors, Meaning, State, status_table

SERVICE = "https://services1.arcgis.com/5NARefyPVtAeuJPU/arcgis/rest/services/Food_Inspections/FeatureServer"
PLACES, INSPECTIONS = "places", "inspections"
UNSTATED = Meaning(State.FIXES_OWED, Doors.UNKNOWN)
# Placards: https://emd.saccounty.gov/us/en/environmental-health/retail-food-protection-program/gyr-placard-program.html
STATUSES = status_table(
    {
        "PASS": GOOD,
        "IN COMPLIANCE": GOOD,
        "CONDITIONAL PASS": FIXES_OWED,
        "MINOR VIOLATIONS": UNSTATED,
        "CRITICAL VIOLATIONS": UNSTATED,
        "CLOSED": CLOSED,
        "SUSPENSION OF PERMIT TO OPERATE": CLOSED,
        "REINSTATEMENT OF PERMIT FOLLOWING SUSPENSION": Meaning(State.NO_GRADE, Doors.OPEN),
        "NOT APPLICABLE": NO_GRADE,
        "Mobile Food Facility Permit not approved": NO_GRADE,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save every place's point and the inspections since the date."""
    save_arcgis(saver, f"{SERVICE}/0", PLACES, columns="Facility_ID")
    columns = (
        "Facility_ID,Facility_Name,Facility_Address,Inspection_Service,Inspection_Type,Inspection_Result,"
        "Inspection_Date,Inspection_Report,Violation_Description"
    )
    save_arcgis(saver, f"{SERVICE}/1", INSPECTIONS, columns=columns, where=f"Inspection_Date >= DATE '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    points = {text(row, "Facility_ID"): row["geometry"] or {} for row in saved_rows(folder, PLACES)}
    for row in saved_rows(folder, INSPECTIONS):
        yield _visit(row, points.get(text(row, "Facility_ID"), {}))


def _visit(row: Row, point: Row) -> Visit:
    street, _, city = text(row, "Facility_Address").rpartition(", ")
    town, _, postcode = city.rpartition(" ")
    cited = text(row, "Violation_Description")
    link = text(row, "Inspection_Report")
    return Visit(
        id=link.rpartition("=")[2] or str(row["OBJECTID"]),
        place_id=text(row, "Facility_ID"),
        name=text(row, "Facility_Name"),
        address=street,
        city=town,
        zip=postcode,
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=epoch_day(row, "Inspection_Date"),
        kind=f"{text(row, 'Inspection_Type')} {text(row, 'Inspection_Service')}".capitalize(),
        result=text(row, "Inspection_Result"),
        link=link,
        findings=(Finding(cited.capitalize()),) if cited else (),
    )


AGENCY = Agency(
    id="sacramento-county",
    name="Sacramento County Environmental Management Department",
    area="Sacramento County, California",
    state="CA",
    page_url="https://emd.saccounty.gov/us/en/environmental-health/retail-food-protection-program.html",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
)
