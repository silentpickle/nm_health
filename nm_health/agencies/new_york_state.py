# Copyright (c) 2026 nm_health contributors
"""New York State outside New York City: one row per violation. It gives no overall result."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import NO_GRADE, status_table

RESOURCE = "https://health.data.ny.gov/resource/2hcc-shji.json"
FILE = "violations"
COLUMNS = (
    "nys_health_operation_id,operation_name,facility_address,facility_city,facility_postal_zipcode,date_of_inspection,"
    "inspection_type,violation_item,violation_description,critical_violation,latitude,longitude"
)
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})


def fetch(saver: Saver, since: date) -> None:
    """Save violations of inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"date_of_inspection >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per place, day and kind of inspection."""
    keys = ("nys_health_operation_id", "date_of_inspection", "inspection_type")
    for rows in groups(saved_rows(folder, FILE), *keys).values():
        yield _visit(rows)


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    place, on, kind = text(row, "nys_health_operation_id"), day(row, "date_of_inspection"), text(row, "inspection_type")
    return Visit(
        id=f"{place}/{on}/{kind}",
        place_id=place,
        name=text(row, "operation_name"),
        address=text(row, "facility_address"),
        city=text(row, "facility_city").title(),
        zip=text(row, "facility_postal_zipcode"),
        lat=number(row, "latitude"),
        lng=number(row, "longitude"),
        date=on,
        kind=kind,
        result=NO_RESULT,
        link=f"{RESOURCE}?nys_health_operation_id={place}",
        findings=tuple(_finding(r) for r in rows if text(r, "violation_item") not in ("", "None")),
    )


def _finding(row: Row) -> Finding:
    serious = text(row, "critical_violation") == "Critical Violation"
    return Finding(text(row, "violation_description"), text(row, "violation_item"), serious=serious)


AGENCY = Agency(
    id="new-york-state",
    name="New York State Department of Health",
    area="New York State outside New York City",
    state="NY",
    page_url="https://health.data.ny.gov/d/2hcc-shji",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The state lists violations only: no grade, no pass or fail, and no closures.",
)
