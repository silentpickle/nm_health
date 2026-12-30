# Copyright (c) 2026 nm_health contributors
"""Allegheny County, Pennsylvania (Pittsburgh): the placard each inspection ended with."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.parse import quote

from nm_health.agencies.collect import Row, Saver, day, saved_csv, slugged, text
from nm_health.agencies.record import Agency, Visit
from nm_health.statuses import CLOSED, FAILING, GOOD, Doors, Meaning, State, status_table

SITE = "https://data.wprdc.org"
RESOURCE = "1c9cf8d8-f3db-4364-b925-d7078c2fb02f"
RECORD = f"{SITE}/api/3/action/datastore_search?resource_id={RESOURCE}&filters="
FILE = "inspections.csv"
# https://www.alleghenycounty.us/Services/Health-Department/Food-Safety/Alerts-Closures-and-Enforcements
STATUSES = status_table(
    {
        "Inspected & Permitted": GOOD,
        "Follow Up Required": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "Consumer Alert": FAILING,  # the yellow placard: open, with risky violations remaining
        "Ordered to Close": CLOSED,
        "Imminent Hazzard - Closure": CLOSED,  # the county's spelling
        # About a permit or access, not a health finding.
        "No Entry - Closure": Meaning(State.NO_GRADE, Doors.CLOSED),
        "Inspected / Permit Denied": Meaning(State.NO_GRADE, Doors.UNKNOWN),
    }
)


def fetch(saver: Saver, _since: date) -> None:
    """Save the whole table; the site's robots.txt invites programs to use this download."""
    saver.get(f"{SITE}/datastore/dump/{RESOURCE}", FILE)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    yield from map(_visit, saved_csv(folder, FILE))


def _visit(row: Row) -> Visit:
    name, address = text(row, "facility_name"), f"{text(row, 'num')} {text(row, 'street')}".strip()
    number, post = text(row, "inspection_id"), text(row, "zip_code")
    return Visit(
        id=number,
        place_id=slugged(name, address, post),
        name=name,
        address=address,
        city=text(row, "city").title(),
        zip=post,
        date=day(row, "inspect_dt"),
        order=number,
        kind=text(row, "inspection_purpose"),
        result=text(row, "placard_desc"),
        link=RECORD + quote(f'{{"inspection_id":"{number}"}}'),
    )


AGENCY = Agency(
    id="allegheny-county",
    name="Allegheny County Health Department",
    area="Allegheny County, Pennsylvania (Pittsburgh)",
    state="PA",
    page_url=f"{SITE}/dataset/allegheny-county-restaurant-food-facility-inspection-violations",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The county's data stops in July 2026 and lists no violations.",
)
