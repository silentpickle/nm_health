# Copyright (c) 2026 nm_health contributors
"""South Carolina Department of Agriculture: every retail food inspection in the state, with a PDF for each."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, epoch_day, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Visit
from nm_health.statuses import CLOSED, GOOD, Doors, Meaning, State, status_table

SERVICE = "https://services5.arcgis.com/G4BLIH7rTQoIjCFv/arcgis/rest/services/Restaurants/FeatureServer"
REPORT = "https://pubdoc.dhec.sc.gov/inspection/{}.pdf"
PLACES, INSPECTIONS = "places", "inspections"
STATUSES = status_table(
    {
        "A": GOOD,
        # The grades page says "need improvement" and "need significant improvement", not whether the doors stay open.
        "B": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "C": Meaning(State.FAILING, Doors.UNKNOWN),
        "S": CLOSED,  # the PDF is a "Retail Food Suspension Notification"
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save every permit's point and the inspections since the date."""
    save_arcgis(saver, f"{SERVICE}/0", PLACES, columns="PERMIT_ID")
    columns = "PERMIT_ID,FACILITY,ADDRESS,CITY,ZIPCODE,POSTED_GRADE,INSP_DATE,AuditResultGlobalID,AuditTypeName"
    save_arcgis(saver, f"{SERVICE}/4", INSPECTIONS, columns=columns, where=f"INSP_DATE >= DATE '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection row."""
    points = {text(row, "PERMIT_ID"): row["geometry"] or {} for row in saved_rows(folder, PLACES)}
    for row in saved_rows(folder, INSPECTIONS):
        yield _visit(row, points.get(text(row, "PERMIT_ID"), {}))


def _visit(row: Row, point: Row) -> Visit:
    report = text(row, "AuditResultGlobalID")
    return Visit(
        id=report,
        place_id=text(row, "PERMIT_ID"),
        name=text(row, "FACILITY"),
        address=text(row, "ADDRESS"),
        city=text(row, "CITY").title(),
        zip=text(row, "ZIPCODE"),
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=epoch_day(row, "INSP_DATE"),
        kind=text(row, "AuditTypeName"),
        result=text(row, "POSTED_GRADE"),
        link=REPORT.format(report),
    )


AGENCY = Agency(
    id="south-carolina",
    name="South Carolina Department of Agriculture",
    area="South Carolina",
    state="SC",
    page_url="https://agriculture.sc.gov/permits-and-inspections/retail-food-safety/understanding-restaurant-inspections/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="S is a permit suspension. The state does not say whether a B or C place stays open.",
)
