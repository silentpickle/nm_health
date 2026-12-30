# Copyright (c) 2026 nm_health contributors
"""New York City: restaurants and college cafeterias. One row per violation; a closure is in `action`, not the grade."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, Doors, Meaning, State, status_table

RESOURCE = "https://data.cityofnewyork.us/resource/43nn-pn8j.json"
FILE = "violations"
COLUMNS = (
    "camis,dba,boro,building,street,zipcode,inspection_date,action,violation_code,violation_description,"
    "critical_flag,score,grade,inspection_type,latitude,longitude"
)
CITED = "Violations were cited in the following area(s)."
PENDING = Meaning(State.NO_GRADE, Doors.OPEN)
# Grades: the "About NYC Restaurant Inspection Data" attachment on the dataset's page.
STATUSES = status_table(
    {
        "Grade A": GOOD,
        "Grade B": FIXES_OWED,
        "Grade C": FIXES_OWED,
        "Grade pending": PENDING,
        "Not yet graded": PENDING,
        CITED: FIXES_OWED,
        "No violations were recorded at the time of this inspection.": GOOD,
        "Establishment Closed by DOHMH.": CLOSED,
        "Establishment re-closed by DOHMH.": CLOSED,
        "Establishment re-opened by DOHMH.": PENDING,
    }
)
GRADES = {
    "A": "Grade A",
    "B": "Grade B",
    "C": "Grade C",
    "Z": "Grade pending",
    "P": "Grade pending",
    "N": "Not yet graded",
}
CLOSED_ACTION = "Establishment Closed by DOHMH."


def fetch(saver: Saver, since: date) -> None:
    """Save violations of inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_date >= '{since}'")


def result(action: str, grade: str) -> str:
    """The grade when violations were only cited; an action that closes or reopens always wins."""
    if action.startswith(CLOSED_ACTION):
        return CLOSED_ACTION
    return GRADES.get(grade, action) if action == CITED else action


def read(folder: Path) -> Iterator[Visit]:
    """One visit per restaurant, day and kind of inspection."""
    found = groups(saved_rows(folder, FILE), "camis", "inspection_date", "inspection_type", "action")
    for rows in found.values():
        yield _visit(rows)


def _visit(rows: list[Row]) -> Visit:
    row = rows[0]
    place, on, kind = text(row, "camis"), day(row, "inspection_date"), text(row, "inspection_type")
    graded = next((text(r, "grade") for r in rows if text(r, "grade")), "")
    word = result(text(row, "action"), graded)
    return Visit(
        id=f"{place}/{on}/{kind}/{word}",
        place_id=place,
        name=text(row, "dba"),
        address=f"{text(row, 'building')} {text(row, 'street')}",
        city=text(row, "boro"),
        zip=text(row, "zipcode"),
        lat=number(row, "latitude"),
        lng=number(row, "longitude"),
        date=on,
        kind=kind,
        result=word,
        score=text(row, "score"),
        link=f"{RESOURCE}?camis={place}",
        findings=tuple(_finding(r) for r in rows if text(r, "violation_code")),
    )


def _finding(row: Row) -> Finding:
    serious = text(row, "critical_flag") == "Critical"
    return Finding(text(row, "violation_description"), text(row, "violation_code"), serious=serious)


AGENCY = Agency(
    id="new-york-city",
    name="New York City Department of Health and Mental Hygiene",
    area="New York City",
    state="NY",
    page_url="https://data.cityofnewyork.us/Health/DOHMH-New-York-City-Restaurant-Inspection-Results/43nn-pn8j",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="Only restaurants still active are in the data. Scores and grades can change after a hearing.",
)
