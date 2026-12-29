# Copyright (c) 2026 nm_health contributors
"""Alameda County, California: a placard colour on every row, one row per violation."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, status_table

LAYER = "https://services5.arcgis.com/ROBnTHSNjoZ2Wm1P/arcgis/rest/services/Restaurant_Inspections/FeatureServer/0"
FILE = "violations"
COLUMNS = "Facility_ID,Facility_Name,Address,City,Zip,Activity_Date,Service,Violation_Description,Grade"
PLACARDS = {"G": "Green (pass)", "Y": "Yellow (conditional pass)", "R": "Red (closed)"}
# https://deh.acgov.org/operations/food-safety.page: a red placard is a notice of closure.
STATUSES = status_table({PLACARDS["G"]: GOOD, PLACARDS["Y"]: FIXES_OWED, PLACARDS["R"]: CLOSED})


def fetch(saver: Saver, since: date) -> None:
    """Save rows since the date."""
    save_arcgis(saver, LAYER, FILE, columns=COLUMNS, where=f"Activity_Date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per place, day, service and placard."""
    keys = ("Facility_ID", "Activity_Date", "Service", "Grade")
    upper = ({**row, "Grade": text(row, "Grade").upper()} for row in saved_rows(folder, FILE))
    for key, rows in groups(upper, *keys).items():
        yield _visit("/".join(key), rows)


def _visit(visit_id: str, rows: list[Row]) -> Visit:
    row = rows[0]
    point, place, grade = row.get("geometry") or {}, text(row, "Facility_ID"), text(row, "Grade")
    cited = dict.fromkeys(text(r, "Violation_Description") for r in rows)
    return Visit(
        id=visit_id,
        place_id=place,
        name=text(row, "Facility_Name"),
        address=text(row, "Address"),
        city=text(row, "City").title(),
        zip=text(row, "Zip"),
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=text(row, "Activity_Date"),
        result=PLACARDS.get(grade, grade),
        link=f"{LAYER}/query?where=Facility_ID=%27{place}%27&outFields=*&f=html",
        findings=tuple(Finding(words) for words in cited if words),
    )


AGENCY = Agency(
    id="alameda-county",
    name="Alameda County Department of Environmental Health",
    area="Alameda County, California",
    state="CA",
    page_url="https://deh.acgov.org/operations/food-safety.page",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The county's data stops in July 2026. It leaves out Berkeley, which has its own inspectors.",
)
