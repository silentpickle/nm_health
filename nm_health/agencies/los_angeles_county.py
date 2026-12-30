# Copyright (c) 2026 nm_health contributors
"""Los Angeles County: a quarterly file of three years, so up to three months behind."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, saved_csv, text, us_day
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, GOOD, Doors, Meaning, State, status_table

ITEM = "https://www.arcgis.com/sharing/rest/content/items/{}/data"
INSPECTIONS, VIOLATIONS = "inspections.csv", "violations.csv"
BELOW_C = "Score below 70"
# Item 52 is marked when a permit was suspended or revoked over a danger to health or repeated violations, or a place was
# closed for having no permit: publichealth.lacounty.gov/eh/inspection/retail-food-inspection-guide.htm
SUSPENDED = "Permit suspended, revoked, or modified"
# publichealth.lacounty.gov/eh/inspection/grading-posting-requirements-retail-food-facilities.htm
STATUSES = status_table(
    {
        "A": GOOD,
        "B": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "C": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        BELOW_C: Meaning(State.FAILING, Doors.UNKNOWN),  # a score card is posted instead of a grade
        SUSPENDED: CLOSED,
    }
)
LOWEST_C = 70


def fetch(saver: Saver, _since: date) -> None:
    """Save the county's two files."""
    saver.get(ITEM.format("19b6607ac82c4512b10811870975dbdc"), INSPECTIONS)
    saver.get(ITEM.format("5eaea9f89b7549ee841da7617d3a9cba"), VIOLATIONS)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    cited = groups(saved_csv(folder, VIOLATIONS), "SERIAL NUMBER")
    for row in saved_csv(folder, INSPECTIONS):
        yield _visit(row, cited.get((text(row, "SERIAL NUMBER"),), []))


def _visit(row: Row, cited: list[Row]) -> Visit:
    serial, score = text(row, "SERIAL NUMBER"), text(row, "SCORE")
    below = score != "" and float(score) < LOWEST_C
    grade, kind = text(row, "GRADE"), text(row, "SERVICE DESCRIPTION").capitalize()
    findings = tuple(_finding(r) for r in cited)
    suspended = any(finding.text.casefold() == SUSPENDED.casefold() for finding in findings)
    return Visit(
        id=serial,
        place_id=text(row, "RECORD ID"),
        name=text(row, "PROGRAM NAME") or text(row, "FACILITY NAME"),
        address=text(row, "FACILITY ADDRESS"),
        city=text(row, "FACILITY CITY").title(),
        zip=text(row, "FACILITY ZIP"),
        date=us_day(row, "ACTIVITY DATE"),
        order=serial,
        kind=f"{kind}, graded {grade}" if suspended and grade else kind,
        result=SUSPENDED if suspended else grade or (BELOW_C if below else ""),
        score=score,
        link=AGENCY.page_url,
        findings=findings,
    )


def _finding(row: Row) -> Finding:
    number, _, rule = text(row, "VIOLATION DESCRIPTION").partition(". ")
    return Finding(rule or number, text(row, "VIOLATION CODE") if rule else "")


AGENCY = Agency(
    id="los-angeles-county",
    name="Los Angeles County Department of Public Health",
    area="Los Angeles County, California, except Long Beach, Pasadena and Vernon",
    state="CA",
    page_url="http://publichealth.lacounty.gov/eh/i-want-to/view-inspection-results.htm",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "Published every three months. An inspection that found the permit suspended or revoked, or no permit at all, is "
        "shown closed that day, whatever its grade. Visits that reopen a place aren't in this data, so it may have "
        "reopened soon after. The county's own site lists closures and reopenings."
    ),
)
