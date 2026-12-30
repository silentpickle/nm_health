# Copyright (c) 2026 nm_health contributors
"""Delaware: violations only, with no result and no place number."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, slugged, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import NO_GRADE, status_table

RESOURCE = "https://data.delaware.gov/resource/384s-wygj.json"
FILE = "violations"
COLUMNS = "restname,restaddress,restcity,restzip,insp_date,insp_type,violation,vio_desc,geocoded_column"
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})


def fetch(saver: Saver, since: date) -> None:
    """Save violations of inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"insp_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per name, address, day and kind."""
    for rows in groups(saved_rows(folder, FILE), "restname", "restaddress", "insp_date", "insp_type").values():
        yield _visit(rows)


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    name, address, on = text(row, "restname"), text(row, "restaddress"), day(row, "insp_date")
    point = row.get("geocoded_column") or {}
    return Visit(
        id=f"{name}/{address}/{on}/{text(row, 'insp_type')}",
        place_id=slugged(name, address),
        name=name,
        address=address,
        city=text(row, "restcity").title(),
        zip=text(row, "restzip"),
        lat=number(point, "latitude"),
        lng=number(point, "longitude"),
        date=on,
        kind=text(row, "insp_type"),
        result=NO_RESULT,
        link=f"{RESOURCE}?{urlencode({'restname': row['restname'], 'insp_date': row['insp_date']})}",
        findings=tuple(dict.fromkeys(Finding(text(r, "vio_desc"), text(r, "violation")) for r in rows)),
    )


AGENCY = Agency(
    id="delaware",
    name="Delaware Division of Public Health",
    area="Delaware",
    state="DE",
    page_url="https://data.delaware.gov/d/384s-wygj",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The state publishes the violations found, with no overall result and no closures.",
)
