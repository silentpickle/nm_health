# Copyright (c) 2026 nm_health contributors
"""Florida Division of Hotels and Restaurants: restaurant inspections statewide.

Seven district files hold the fiscal year so far, from July 1. One workbook holds each year before.
"""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, saved_csv, saved_sheet, text, us_day
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, FAILING, FIXES_OWED, GOOD, Doors, Meaning, State, status_table

DISTRICTS = range(1, 8)
EXTRACT = "https://www2.myfloridalicense.com/sto/file_download/extracts/{}fdinspi.csv"
PAST_YEAR = "https://www2.myfloridalicense.com/hr/inspections/fdinspi_{}.xlsx"
YEAR_START = 7  # July
CENTURY = 100
DETAIL = "https://www.myfloridalicense.com/inspectionDetail.asp?InspVisitID={}&id={}"
ZIP_DIGITS = 5
PRIORITIES = ("High Priority", "Intermediate", "Basic")
# The workbooks' names for the district files' columns.
COLUMNS = {
    "INSP_VST_ID": "Inspection Visit ID",
    "LIC_ID": "License ID",
    "DBA_NAME": "Business (DBA-Does Business As) Name",
    "LOC_ADDRESS": "Location Address",
    "LOC_CITY": "Location City",
    "LOC_ZIP": "Location Zip Code",
    "INSP_DATE": "Inspection Date",
    "INSP_NO": "Inspection Number",
    "VISIT_NO": "Visit Number",
    "INSPTYPE": "Inspection Type",
    "DISPOSITION": "Inspection Disposition",
    "HIGH_VIOL": "Number of High Priority Violations",
    "INTERMED_VIOL": "Number of Intermediate Violations",
    "BASIC_VIOL": "Number of Basic Violations",
}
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


def fetch(saver: Saver, since: date) -> None:
    """Save the seven district files, and the workbook of each finished year since the date."""
    for district in DISTRICTS:
        saver.get(EXTRACT.format(district), f"district-{district}.csv")
    for years in past_years(since, today_utc().date()):
        saver.once(PAST_YEAR.format(years), f"year-{years}.xlsx")


def past_years(since: date, today: date) -> list[str]:
    """'2526' for the year from July 2025 to June 2026: each one finished by today, from the one `since` falls in."""
    first, current = (day.year - (day.month < YEAR_START) for day in (since, today))
    return [f"{year % CENTURY:02d}{(year + 1) % CENTURY:02d}" for year in range(first, current)]


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    for district in DISTRICTS:
        yield from map(_visit, saved_csv(folder, f"district-{district}.csv"))
    for saved in sorted(folder.glob("year-*.xlsx.gz")):
        rows = saved_sheet(folder, saved.name.removesuffix(".gz"))
        yield from (_visit({name: row[column] for column, name in COLUMNS.items()}) for row in rows)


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
    state="FL",
    page_url="https://www2.myfloridalicense.com/hotels-restaurants/public-records/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The files count violations; each inspection's own page has the inspector's notes.",
)
