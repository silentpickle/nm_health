# Copyright (c) 2026 nm_health contributors
"""Montgomery County, Maryland: one row per inspection, repeated many times over in the dataset."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, GOOD, NO_GRADE, Doors, Meaning, State, status_table

RESOURCE = "https://data.montgomerycountymd.gov/resource/dkrp-gr48.json"
FILE = "inspections"
ITEMS = (
    "food_from_approved_source",
    "food_protected_from_contamination",
    "workers_restricted",
    "proper_hand_washing",
    "cooling_time_and_temperature",
    "cold_holding_temperature",
    "hot_holding_temperature",
    "cooking_time_and_temperature",
    "reheating_time_and_temperature",
    "hot_and_cold_running_water_provided",
    "proper_sewage_disposal",
    "toxic_substances_and_pesticides",
    "rodents_and_insects",
)
COLUMNS = (
    "distinct inspection_number,registration_number,business_name,address,city,zip,inspection_type,"
    "inspection_start_date,status,location,"
) + ",".join(ITEMS)
CITED = ("Out of Compliance", "Corrected Onsite")
STATUSES = status_table(
    {
        "Pass": GOOD,
        "Fail": Meaning(State.FAILING, Doors.UNKNOWN),
        "Closed": CLOSED,
        "Incomplete": NO_GRADE,
        "Cancelled": NO_GRADE,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save each different row of inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_start_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection number and place."""
    for rows in groups(saved_rows(folder, FILE), "inspection_number", "registration_number").values():
        yield _visit(rows[0])


def _visit(row: Row) -> Visit:
    inspection, registration = text(row, "inspection_number"), text(row, "registration_number")
    lng, lat = (row.get("location") or {}).get("coordinates", (None, None))
    point = {"lat": lat, "lng": lng}
    return Visit(
        id=f"{inspection}/{registration}",
        place_id=registration,
        name=text(row, "business_name"),
        address=text(row, "address"),
        city=text(row, "city").title(),
        zip=text(row, "zip"),
        lat=number(point, "lat"),
        lng=number(point, "lng"),
        date=day(row, "inspection_start_date"),
        order=inspection,
        kind=text(row, "inspection_type"),
        result=text(row, "status"),
        link=f"{RESOURCE}?inspection_number={inspection}&$limit=1",
        findings=tuple(_finding(item, text(row, item)) for item in ITEMS if text(row, item) in CITED),
    )


def _finding(item: str, finding: str) -> Finding:
    return Finding(f"{item.replace('_', ' ').capitalize()}: {finding.lower()}")


AGENCY = Agency(
    id="montgomery-county",
    name="Montgomery County Licensure and Regulatory Services",
    area="Montgomery County, Maryland",
    state="MD",
    page_url="https://data.montgomerycountymd.gov/d/dkrp-gr48",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The county says a closed place may have re-opened before its re-inspection is posted.",
)
