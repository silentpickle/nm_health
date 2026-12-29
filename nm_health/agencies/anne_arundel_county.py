# Copyright (c) 2026 nm_health contributors
"""Anne Arundel County, Maryland: inspections with critical items, closures and reopenings, no other result."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, save_arcgis, saved_rows, slugged, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, NO_GRADE, Doors, Meaning, State, status_table

LAYER = (
    "https://services2.arcgis.com/nUoGCkM6W8Wqdvvh/arcgis/rest/services/DOH_Restaurant_Inspection_Dataset_"
    "/FeatureServer/0"
)
FILE = "inspections"
ITEMS = ("1", "2", "3", "4", "5", "6a", "6b", "7a", "7b", "8", "9")
NO_RESULT = "No overall result given"
STATUSES = status_table(
    {"CLOSURE": CLOSED, "RE OPENED": Meaning(State.NO_GRADE, Doors.OPEN), NO_RESULT: NO_GRADE},
)


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date."""
    items = ",".join(f"critical_item_{item}" for item in ITEMS)
    columns = f"date,facility_name,facility_address,zip_code,inspection_type,closure_re_open,{items}"
    save_arcgis(saver, LAYER, FILE, columns=columns, where=f"date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per place, day, kind and result; a few are split over two rows."""
    keys = ("facility_name", "facility_address", "date", "inspection_type", "closure_re_open")
    for key, rows in groups(saved_rows(folder, FILE), *keys).items():
        yield _visit("/".join(key), rows)


def _visit(visit_id: str, rows: list[Row]) -> Visit:
    row = rows[0]
    name, address = text(row, "facility_name"), text(row, "facility_address")
    cited = (item for item in ITEMS if any(text(r, f"critical_item_{item}") for r in rows))
    return Visit(
        id=visit_id,
        place_id=slugged(name, address),
        name=name,
        address=address,
        zip=text(row, "zip_code"),
        date=text(row, "date"),
        kind=text(row, "inspection_type"),
        result=text(row, "closure_re_open") or NO_RESULT,
        link=f"{LAYER}/query?where=FID={row['FID']}&outFields=*&f=html",
        findings=tuple(Finding(f"Critical item {item}", serious=True) for item in cited),
    )


AGENCY = Agency(
    id="anne-arundel-county",
    name="Anne Arundel County Department of Health",
    area="Anne Arundel County, Maryland",
    state="MD",
    page_url="https://www.aahealth.org/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The county gives critical items by number only, and no result except a closure or reopening.",
)
