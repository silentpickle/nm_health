# Copyright (c) 2026 nm_health contributors
"""Cambridge, Massachusetts: violations of each sanitary inspection, with no result."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, slugged, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import NO_GRADE, status_table

RESOURCE = "https://data.cambridgema.gov/resource/ryb9-qzmw.json"
FILE = "violations"
COLUMNS = "id,full_address,business_name,code_number,code_description,case_open_date,latitude,longitude"
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})


def fetch(saver: Saver, since: date) -> None:
    """Save cases opened since the date; a row without a date names no place, so it can't be used."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"case_open_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per case."""
    for rows in groups(saved_rows(folder, FILE), "id").values():
        yield _visit(rows)


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    name, where = text(row, "business_name"), text(row, "full_address")
    address, _, rest = where.partition(", ")
    return Visit(
        id=text(row, "id"),
        place_id=slugged(name, address),
        name=name,
        address=address,
        city="Cambridge",
        zip=rest.rpartition(" ")[2],
        lat=number(row, "latitude"),
        lng=number(row, "longitude"),
        date=day(row, "case_open_date"),
        order=text(row, "id"),
        result=NO_RESULT,
        link=f"{RESOURCE}?id={text(row, 'id')}",
        findings=tuple(dict.fromkeys(Finding(text(r, "code_description"), text(r, "code_number")) for r in rows)),
    )


AGENCY = Agency(
    id="cambridge",
    name="Cambridge Inspectional Services Department",
    area="Cambridge, Massachusetts",
    state="MA",
    page_url="https://data.cambridgema.gov/d/ryb9-qzmw",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The city publishes the violations found, with no overall result and no closures.",
)
