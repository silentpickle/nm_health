# Copyright (c) 2026 nm_health contributors
"""Cincinnati: one row per violation, some repeated. One inspection number can cover several visits."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import FIXES_OWED, GOOD, NO_GRADE, Doors, Meaning, State, status_table

RESOURCE = "https://data.cincinnati-oh.gov/resource/rg6p-b3h3.json"
FILE = "violations"
SEQUENCE_DIGITS = 9
COLUMNS = (
    "license_no,business_name,address,postal_code,latitude,longitude,recordnum_insp,insp_type,action_date,"
    "action_sequence,action_status,code,violation_description,violation_comments"
)
STATUSES = status_table(
    {
        "Approved - No Violations": GOOD,
        "Approved - Violations Abated": GOOD,
        "Approved - Minor Violations": FIXES_OWED,
        "Not In Compliance": Meaning(State.FAILING, Doors.UNKNOWN),
        "Cancelled": NO_GRADE,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save violations of visits since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"action_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection and action."""
    for rows in groups(saved_rows(folder, FILE), "recordnum_insp", "action_sequence").values():
        yield _visit(rows)


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    inspection = text(row, "recordnum_insp")
    return Visit(
        id=f"{inspection}/{text(row, 'action_sequence')}",
        place_id=text(row, "license_no"),
        name=text(row, "business_name"),
        address=text(row, "address"),
        city="Cincinnati",
        zip=text(row, "postal_code"),
        lat=number(row, "latitude"),
        lng=number(row, "longitude"),
        date=day(row, "action_date"),
        order=text(row, "action_sequence").zfill(SEQUENCE_DIGITS),
        kind=text(row, "insp_type").capitalize(),
        result=text(row, "action_status"),
        link=f"{RESOURCE}?recordnum_insp={inspection}",
        findings=tuple(dict.fromkeys(_finding(r) for r in rows if text(r, "code"))),
    )


def _finding(row: Row) -> Finding:
    code = text(row, "code")
    rule = text(row, "violation_description").removeprefix(f"{code} - ")
    return Finding(rule, code, text(row, "violation_comments"))


AGENCY = Agency(
    id="cincinnati",
    name="Cincinnati Health Department",
    area="Cincinnati, Ohio",
    state="OH",
    page_url="https://data.cincinnati-oh.gov/d/rg6p-b3h3",
    statuses=STATUSES,
    undefined=(
        "Approved - No Violations",
        "Approved - Violations Abated",
        "Approved - Minor Violations",
        "Not In Compliance",
    ),
    fetch=fetch,
    read=read,
    caution="The city doesn't mark closures or define its result words.",
)
