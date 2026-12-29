# Copyright (c) 2026 nm_health contributors
"""King County, Washington (Seattle): one row per violation, with its own yes/no column for a closure."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, NO_GRADE, status_table

RESOURCE = "https://data.kingcounty.gov/resource/r878-4sxa.json"
FILE = "violations"
COLUMNS = (
    "business_id,name,address,city,zip_code,inspection_date,inspection_serial_num,inspection_type,inspection_result,"
    "inspection_closed_business,inspection_score,violation_type,violation_description"
)
SHUT = "Closed by the inspection"
STATUSES = status_table(
    {
        "Satisfactory": GOOD,
        # Any one "red critical" violation makes an inspection unsatisfactory, and most get no return visit, so this is
        # lesser than Albuquerque's word of the same name.
        "Unsatisfactory": FIXES_OWED,
        "Complete": NO_GRADE,  # an educational visit
        SHUT: CLOSED,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save violations of inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection serial number."""
    for rows in groups(saved_rows(folder, FILE), "inspection_serial_num").values():
        yield _visit(rows)


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    shut = text(row, "inspection_closed_business") == "Yes"
    return Visit(
        id=text(row, "inspection_serial_num"),
        place_id=text(row, "business_id"),
        name=text(row, "name"),
        address=text(row, "address"),
        city=text(row, "city").title(),
        zip=text(row, "zip_code"),
        date=day(row, "inspection_date"),
        kind=text(row, "inspection_type"),
        result=SHUT if shut else text(row, "inspection_result"),
        score=text(row, "inspection_score").removesuffix(".00"),
        link=f"{RESOURCE}?inspection_serial_num={text(row, 'inspection_serial_num')}",
        findings=tuple(_finding(r) for r in rows if text(r, "violation_description")),
    )


def _finding(row: Row) -> Finding:
    code, _, rule = text(row, "violation_description").partition(" - ")
    return Finding(rule or code, code if rule else "", serious=text(row, "violation_type") == "RED")


AGENCY = Agency(
    id="king-county",
    name="Public Health - Seattle & King County",
    area="King County, Washington (Seattle)",
    state="WA",
    page_url="https://data.kingcounty.gov/Health-Wellness/Food-Establishment-Inspection-Data/r878-4sxa",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="A higher score is worse: it counts violation points.",
)
