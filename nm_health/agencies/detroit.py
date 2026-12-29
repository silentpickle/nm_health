# Copyright (c) 2026 nm_health contributors
"""Detroit: inspections, places and violations in three tables."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

SERVICE = (
    "https://services2.arcgis.com/qvkbeam7Wirps6zC/arcgis/rest/services/"
    "food_service_establishment_inspections/FeatureServer"
)
PLACES, INSPECTIONS, VIOLATIONS = "places", "inspections", "violations"
COMPLIANCE = {"True": "In compliance", "False": "Not in compliance"}
NOT_MADE = "No inspection made"
STATUSES = status_table(
    {
        "In compliance": GOOD,
        "Not in compliance": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        NOT_MADE: NO_GRADE,
    }
)
# Visit types where nothing was inspected; the table still marks them "in compliance".
UNINSPECTED = ("Attempt", "Closed")


def fetch(saver: Saver, since: date) -> None:
    """Save every place, and inspections and violations since the date."""
    save_arcgis(saver, f"{SERVICE}/0", PLACES, columns="establishment_id,address,zip_code")
    where = f"inspection_date >= DATE '{since}'"
    inspections = "inspection_id,establishment_id,establishment_name,inspection_date,inspection_type,is_in_compliance"
    save_arcgis(saver, f"{SERVICE}/1", INSPECTIONS, columns=inspections, where=where)
    violations = "inspection_id,violation_code,violation_description,violation_type,problem_description"
    save_arcgis(saver, f"{SERVICE}/2", VIOLATIONS, columns=violations, where=where)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection."""
    places = {text(row, "establishment_id"): row for row in saved_rows(folder, PLACES)}
    cited = groups(saved_rows(folder, VIOLATIONS), "inspection_id")
    for row in saved_rows(folder, INSPECTIONS):
        place = places.get(text(row, "establishment_id"), {})
        yield _visit(row, place, cited.get((text(row, "inspection_id"),), []))


def _visit(row: Row, place: Row, cited: list[Row]) -> Visit:
    inspection, kind = text(row, "inspection_id"), text(row, "inspection_type")
    compliance = text(row, "is_in_compliance")
    point = place.get("geometry") or {}
    return Visit(
        id=inspection,
        place_id=text(row, "establishment_id"),
        name=text(row, "establishment_name"),
        address=text(place, "address"),
        city="Detroit",
        zip=text(place, "zip_code"),
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=text(row, "inspection_date"),
        order=inspection,
        kind=kind,
        result=NOT_MADE if kind.startswith(UNINSPECTED) else COMPLIANCE.get(compliance, compliance),
        link=f"{SERVICE}/1/query?where=inspection_id={inspection}&outFields=*&f=html",
        findings=tuple(_finding(r) for r in cited),
    )


def _finding(row: Row) -> Finding:
    serious = text(row, "violation_type") == "Priority"
    rule = text(row, "violation_description")
    return Finding(rule, text(row, "violation_code"), text(row, "problem_description"), serious)


AGENCY = Agency(
    id="detroit",
    name="Detroit Health Department",
    area="Detroit, Michigan",
    state="MI",
    page_url="https://data.detroitmi.gov/",
    statuses=STATUSES,
    undefined=("In compliance", "Not in compliance"),
    fetch=fetch,
    read=read,
    caution="The city doesn't mark closures.",
)
