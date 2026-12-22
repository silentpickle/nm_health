# Copyright (c) 2026 nm_health contributors
"""Rhode Island: every place, newest inspection first, five at a time; then each place's own inspections."""

import json
from collections.abc import Iterator
from datetime import date, datetime
from itertools import count
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode

from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import NO_GRADE, status_table

SITE = "https://ri.healthinspections.us"
API = f"{SITE}/ri/API/index.cfm"
PLACES, INSPECTIONS = "places", "inspections"
LAST_INSPECTED, INSPECTED, PURPOSE = "Last Inspection Date", "Inspection Date", "Inspection Purpose"
US_DASHES = "%m-%d-%Y"
STATE = " RI "
REPORT = "/_templates/62/Restaurant/_report_full.cfm"
REPORT_KEYS = ("inspID", "domainID", "rtype", "dsn", "public")  # what the report's address needs
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})


def fetch(saver: Saver, since: date) -> None:
    """Save the list back to the date, then each listed place's inspections, unless saved since its last one."""
    listed: dict[str, str] = {}
    for page in count():
        places = _json_rows(saver.get(f"{API}/facilities/{page}/0", f"{PLACES}-{page:05d}.json"))
        days = {str(place["id"]): _day(_labelled(place), LAST_INSPECTED) for place in places}
        recent = {place: day for place, day in days.items() if day >= since.isoformat()}
        listed = {**recent, **listed}
        if len(recent) < len(places) or not places:
            break
    for place, day in listed.items():
        saver.once(f"{API}/inspectionsData/{quote(place)}", f"{INSPECTIONS}-{place}-{day}.json")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection of each listed place."""
    places = {text(row, "id"): row for row in saved_rows(folder, PLACES)}
    for row in saved_rows(folder, INSPECTIONS):
        yield _visit(row, places[text(row, "facilityId")])


def _json_rows(body: bytes) -> list[Row]:
    found = json.loads(body)
    if not isinstance(found, list):
        msg = f"Rhode Island: not a list: {str(found)[:200]}"
        raise SourceError(msg)
    return found


def _labelled(row: Row) -> Row:
    """{"1": "Inspection Date: 12-21-2026"} -> {"Inspection Date": "12-21-2026"}."""
    parts = (str(cell).partition(":") for cell in row["columns"].values())
    return {label: value.strip() for label, colon, value in parts if colon}


def _day(labelled: Row, label: str) -> str:
    value = text(labelled, label)
    return datetime.strptime(value, US_DASHES).date().isoformat() if value else ""  # noqa: DTZ007 - a day, no time


def _link(printable: str) -> str:
    asked = parse_qs(printable.partition("?")[2])
    return f"{SITE}{REPORT}?{urlencode({key: asked[key][0] for key in REPORT_KEYS})}"


def _finding(cited: str) -> Finding:
    code, _, words = cited.partition(" - ")
    return Finding(words.strip().capitalize(), code)


def _visit(row: Row, place: Row) -> Visit:
    about = _labelled(row)
    address, _, zip_code = text(place, "mapAddress").rpartition(STATE)
    cited = (item for items in row["violations"].values() for item in items)
    return Visit(
        id=text(row, "inspectionId"),
        place_id=text(row, "facilityId"),
        name=text(place, "name"),
        address=address,
        zip=zip_code,
        date=_day(about, INSPECTED),
        order=text(row, "inspectionId"),
        kind=text(about, PURPOSE),
        result=NO_RESULT,
        link=_link(row["printablePath"]),
        findings=tuple(dict.fromkeys(map(_finding, cited))),
    )


AGENCY = Agency(
    id="rhode-island",
    name="Rhode Island Department of Health",
    area="Rhode Island",
    page_url=f"{SITE}/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The state publishes the violations found, with no overall result and no closures.",
)
