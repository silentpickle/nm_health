# Copyright (c) 2026 nm_health contributors
"""Chicago: every food inspection, with the inspector's comments."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, number, save_socrata, saved_rows, slugged, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

RESOURCE = "https://data.cityofchicago.org/resource/4ijn-s7e5.json"
FILE = "inspections"
COLUMNS = (
    "inspection_id,dba_name,license_,address,zip,inspection_date,inspection_type,results,violations,latitude,longitude"
)
BETWEEN_VIOLATIONS = " | "
BEFORE_COMMENTS = " - Comments:"
# Meanings: the dataset's own description of its columns.
STATUSES = status_table(
    {
        "Pass": GOOD,
        "Pass w/ Conditions": GOOD,  # serious violations found and corrected during the inspection
        "Fail": Meaning(State.FAILING, Doors.UNKNOWN),  # "does not necessarily mean" the licence is suspended
        "Out of Business": NO_GRADE,
        "No Entry": NO_GRADE,
        "Not Ready": NO_GRADE,
        "Business Not Located": NO_GRADE,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    yield from map(_visit, saved_rows(folder, FILE))


def _visit(row: Row) -> Visit:
    inspection, licence = text(row, "inspection_id"), text(row, "license_")
    unlicensed = licence in ("", "0")
    return Visit(
        id=inspection,
        place_id=slugged(text(row, "dba_name"), text(row, "address")) if unlicensed else licence,
        name=text(row, "dba_name"),
        address=text(row, "address"),
        city="Chicago",
        zip=text(row, "zip"),
        lat=number(row, "latitude"),
        lng=number(row, "longitude"),
        date=day(row, "inspection_date"),
        order=inspection,
        kind=text(row, "inspection_type"),
        result=text(row, "results"),
        link=f"{RESOURCE}?inspection_id={inspection}",
        findings=tuple(_finding(cited) for cited in text(row, "violations").split(BETWEEN_VIOLATIONS) if cited),
    )


def _finding(cited: str) -> Finding:
    title, _, comments = cited.partition(BEFORE_COMMENTS)
    code, _, rule = title.partition(". ")
    return Finding(rule, code, comments.strip())


AGENCY = Agency(
    id="chicago",
    name="Chicago Department of Public Health",
    area="Chicago, Illinois",
    state="IL",
    page_url="https://data.cityofchicago.org/Health-Human-Services/Food-Inspections/4ijn-s7e5",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The city doesn't mark closures: a Fail may or may not have shut the place.",
)
