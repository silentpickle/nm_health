# Copyright (c) 2026 nm_health contributors
"""Marin County, California: one row per violation, with the placard posted at the door."""

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, NO_GRADE, status_table

RESOURCE = "https://data.marincounty.gov/resource/73zb-z5me.json"
FILE = "violations"
COLUMNS = (
    "business_id,business_name,businessaddress,business_city,business_postal_code,inspection_id,inspection_date,"
    "inspection_type,placard,inspection_description,violation_id,violation_code,corrected_on_site"
)
NO_PLACARD = "No placard"
# https://www.marincounty.org/depts/cd/divisions/environmental-health-services/go-for-green
STATUSES = status_table(
    {"Green (pass)": GOOD, "Yellow (conditional pass)": FIXES_OWED, "Red (closed)": CLOSED, NO_PLACARD: NO_GRADE}
)
PLACARDS = {
    "GREEN": "Green (pass)",
    "YELLOW": "Yellow (conditional pass)",
    "RED": "Red (closed)",
    "NA": NO_PLACARD,
    "": NO_PLACARD,
}


def fetch(saver: Saver, since: date) -> None:
    """Save violations of inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection."""
    for rows in groups(saved_rows(folder, FILE), "inspection_id").values():
        yield _visit(rows)


def _plain(row: Row, column: str) -> str:
    """The county wraps its text in quotation marks."""
    return text(row, column).strip('"').strip()


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    point = row.get("businessaddress") or {}
    inspection, placard = text(row, "inspection_id"), text(row, "placard")
    return Visit(
        id=inspection,
        place_id=text(row, "business_id"),
        name=_plain(row, "business_name"),
        address=str(json.loads(point.get("human_address", "{}")).get("address", "")),
        city=_plain(row, "business_city").title(),
        zip=text(row, "business_postal_code"),
        lat=number(point, "latitude"),
        lng=number(point, "longitude"),
        date=day(row, "inspection_date"),
        order=text(row, "inspection_date"),
        kind=text(row, "inspection_type"),
        result=PLACARDS.get(placard, placard),
        link=f"{RESOURCE}?inspection_id={inspection}",
        findings=tuple(dict.fromkeys(_finding(r) for r in rows if _plain(r, "violation_code"))),
    )


def _finding(row: Row) -> Finding:
    fixed = ", corrected on site" if text(row, "corrected_on_site") == "Yes" else ""
    return Finding(f"{_plain(row, 'inspection_description')}{fixed}", _plain(row, "violation_code"))


AGENCY = Agency(
    id="marin-county",
    name="Marin County Environmental Health Services",
    area="Marin County, California",
    state="CA",
    page_url="https://data.marincounty.gov/d/73zb-z5me",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
)
