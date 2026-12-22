# Copyright (c) 2026 nm_health contributors
"""Florida Division of Hotels and Restaurants: restaurant inspections statewide since July 1 (its fiscal year)."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, saved_csv, text, us_day
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FAILING, FIXES_OWED, GOOD, Doors, Meaning, State, status_table

DISTRICTS = range(1, 8)
EXTRACT = "https://www2.myfloridalicense.com/sto/file_download/extracts/{}fdinspi.csv"
DETAIL = "https://www.myfloridalicense.com/inspectionDetail.asp?InspVisitID={}&id={}"
ZIP_DIGITS = 5
PRIORITIES = ("High Priority", "Intermediate", "Basic")
# The division sorts its own words into these groups: .../hotels-restaurants/inspections/inspection-dispositions/
STATUSES = status_table(
    {
        "Inspection Completed - No Further Action": GOOD,
        "Call Back - Complied": GOOD,
        "Emergency Order Callback Complied": GOOD,
        "Warning Issued": FIXES_OWED,
        "Insp. Completed - Warning Given, Pending": FIXES_OWED,
        "Call Back - Extension given, pending": FIXES_OWED,
        "Administrative complaint recommended": FAILING,
        "Call Back - Admin. complaint recommended": FAILING,
        "Emergency order recommended": CLOSED,
        "Emergency Order Callback Not Complied": CLOSED,
        "Emergency Order Callback Time Extension": FIXES_OWED,
        # Operating without a licence: the division lists it as closed, but it is not a health finding.
        "Administrative determination recommended": Meaning(State.NO_GRADE, Doors.CLOSED),
    }
)


def fetch(saver: Saver, _since: date) -> None:
    """Save the seven district files."""
    for district in DISTRICTS:
        saver.get(EXTRACT.format(district), f"district-{district}.csv")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    for district in DISTRICTS:
        for row in saved_csv(folder, f"district-{district}.csv"):
            yield _visit(row)


def _visit(row: Row) -> Visit:
    visit, licence = text(row, "Inspection Visit ID"), text(row, "License ID")
    counts = ((name, text(row, f"Number of {name} Violations")) for name in PRIORITIES)
    return Visit(
        id=visit,
        place_id=licence,
        name=text(row, "Business (DBA-Does Business As) Name"),
        address=text(row, "Location Address"),
        city=text(row, "Location City").title(),
        zip=text(row, "Location Zip Code")[:ZIP_DIGITS],
        date=us_day(row, "Inspection Date"),
        order=f"{text(row, 'Inspection Number')}-{int(row['Visit Number']):03d}",
        kind=text(row, "Inspection Type"),
        result=text(row, "Inspection Disposition"),
        link=DETAIL.format(visit, licence),
        findings=tuple(
            Finding(f"{name} violations: {count}", serious=name == PRIORITIES[0])
            for name, count in counts
            if count not in ("", "0")
        ),
    )


AGENCY = Agency(
    id="florida",
    name="Florida Division of Hotels and Restaurants",
    area="Florida (restaurants)",
    page_url="https://www2.myfloridalicense.com/hotels-restaurants/public-records/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="Starts July 1, 2026. The file counts violations; each inspection's own page has the inspector's notes.",
)
