# Copyright (c) 2026 nm_health contributors
"""San Francisco: one row per inspection."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, status_table

RESOURCE = "https://data.sf.gov/resource/tvy3-wexg.json"
FILE = "inspections"
COLUMNS = (
    "permit_number,dba,street_address,inspection_date,inspection_type,facility_rating_status,violation_codes,"
    "latitude,longitude"
)
STATUSES = status_table({"Pass": GOOD, "Conditional Pass": FIXES_OWED, "Closure": CLOSED})


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row; the city gives no inspection number, so its place in the file tells a day's apart."""
    for position, row in enumerate(saved_rows(folder, FILE)):
        yield _visit(position, row)


def _visit(position: int, row: Row) -> Visit:
    permit, on = text(row, "permit_number"), day(row, "inspection_date")
    cited = text(row, "violation_codes")
    return Visit(
        id=f"{permit}/{on}/{position}",
        place_id=permit,
        name=text(row, "dba"),
        address=text(row, "street_address"),
        city="San Francisco",
        lat=number(row, "latitude"),
        lng=number(row, "longitude"),
        date=on,
        kind=text(row, "inspection_type"),
        result=text(row, "facility_rating_status"),
        link=f"{RESOURCE}?permit_number={permit}",
        findings=(Finding(cited),) if cited else (),
    )


AGENCY = Agency(
    id="san-francisco",
    name="San Francisco Department of Public Health",
    area="San Francisco, California",
    page_url="https://data.sf.gov/d/tvy3-wexg",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
)
