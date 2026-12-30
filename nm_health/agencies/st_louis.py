# Copyright (c) 2026 nm_health contributors
"""St. Louis, Missouri: this year's inspections and violations in one zip, places in two CSV files."""

import csv
import io
from collections.abc import Iterator
from datetime import UTC, date, datetime
from itertools import chain
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, saved_csv, saved_names, saved_zip_member, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import GOOD, Doors, Meaning, State, status_table

PAGE = "https://www.stlouis-mo.gov/data/datasets/dataset.cfm?id=71"
FILES = "https://static.stlouis-mo.gov/open-data/health/food-beverage/"
ZIP = "inspections.zip"
PLACES = ("ESTABLISHMENTS_ACTIVE.csv", "ESTABLISHMENTS_INACTIVE.csv")
MOMENT = "%a %b %d %Y %H:%M:%S GMT%z"
MOMENT_LENGTH = len("Thu Jan 29 2026 18:00:00 GMT-0600")
STATUSES = status_table(
    {
        "Grade A": GOOD,
        "Grade B": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "Grade C": Meaning(State.FAILING, Doors.UNKNOWN),
    }
)


def fetch(saver: Saver, _since: date) -> None:
    """Save the zip and both lists of places."""
    for name in (ZIP, *PLACES):
        saver.get(FILES + name, name)


def _table(folder: Path, prefix: str) -> Iterator[Row]:
    for member in saved_names(folder, ZIP):
        if member.startswith(prefix):
            yield from csv.DictReader(io.StringIO(saved_zip_member(folder, ZIP, member), newline=""))


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection."""
    places = {text(row, "establishmentID"): row for row in chain(*(saved_csv(folder, name) for name in PLACES))}
    cited = groups(_table(folder, "INSPECTION_VIOLATIONS_"), "inspectionID")
    for row in _table(folder, "INSPECTIONS_"):
        place = places.get(text(row, "establishmentID"), {})
        yield _visit(row, place, cited.get((text(row, "inspectionID"),), []))


def _day(row: Row) -> str:
    """'Thu Jan 29 2026 18:00:00 GMT-0600 (...)' is midnight UTC, so the inspection's day is January 30."""
    moment = text(row, "inspectionDate")[:MOMENT_LENGTH]
    return datetime.strptime(moment, MOMENT).astimezone(UTC).date().isoformat()


def _visit(row: Row, place: Row, cited: list[Row]) -> Visit:
    grade = text(row, "grade")
    return Visit(
        id=text(row, "inspectionID"),
        place_id=text(row, "establishmentID"),
        name=text(place, "name"),
        address=text(place, "addressLine1"),
        city="St. Louis",
        zip=text(place, "zip"),
        date=_day(row),
        kind=text(row, "purpose"),
        score=text(row, "score"),
        result=f"Grade {grade}" if grade else "",
        link=PAGE,
        findings=tuple(Finding(text(v, "description"), note=text(v, "comments")) for v in cited),
    )


AGENCY = Agency(
    id="st-louis",
    name="City of St. Louis Department of Health",
    area="St. Louis, Missouri",
    state="MO",
    page_url=PAGE,
    statuses=STATUSES,
    undefined=("Grade A", "Grade B", "Grade C"),
    fetch=fetch,
    read=read,
    caution="The data has no closures, and its page doesn't define the grades.",
)
