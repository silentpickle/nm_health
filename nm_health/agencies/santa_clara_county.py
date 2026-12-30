# Copyright (c) 2026 nm_health contributors
"""Santa Clara County, California (San Jose): places, inspections and violations in three datasets."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, groups, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, status_table

RESOURCE = "https://data.sccgov.org/resource/{}.json"
PLACES, INSPECTIONS, VIOLATIONS = "places", "inspections", "violations"
PLACARDS = {"G": "Green (pass)", "Y": "Yellow (conditional pass)", "R": "Red (closed)"}
STATUSES = status_table(
    {"Green (pass)": GOOD, "Yellow (conditional pass)": FIXES_OWED, "Red (closed)": CLOSED},
)


def fetch(saver: Saver, since: date) -> None:
    """Save the places and violations, and the inspections since the date (without comments, which name staff)."""
    where = f"date >= '{since:%Y%m%d}'"
    places = "business_id,name,address,city,postal_code,latitude,longitude"
    violations = "inspection_id,description,code,critical,violation_comment"
    save_socrata(saver, RESOURCE.format("vuw7-jmjk"), PLACES, columns=places)
    inspections = "business_id,inpsection_id,date,score,result,type"
    save_socrata(saver, RESOURCE.format("2u2d-8jej"), INSPECTIONS, columns=inspections, where=where)
    save_socrata(saver, RESOURCE.format("wkaa-4ccv"), VIOLATIONS, columns=violations)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection of a place the county lists."""
    places = {text(row, "business_id"): row for row in saved_rows(folder, PLACES)}
    cited = groups(saved_rows(folder, VIOLATIONS), "inspection_id")
    for row in saved_rows(folder, INSPECTIONS):
        place = places.get(text(row, "business_id"), {})
        yield _visit(row, place, cited.get((text(row, "inpsection_id"),), []))


def _visit(row: Row, place: Row, cited: list[Row]) -> Visit:
    inspection, placard = text(row, "inpsection_id"), text(row, "result")  # the county's own spelling
    on = text(row, "date")
    return Visit(
        id=inspection,
        place_id=text(row, "business_id"),
        name=text(place, "name"),
        address=text(place, "address"),
        city=text(place, "city").title(),
        zip=text(place, "postal_code"),
        lat=number(place, "latitude"),
        lng=number(place, "longitude"),
        date=date.fromisoformat(on).isoformat() if on else "",
        kind=text(row, "type").capitalize(),
        result=PLACARDS.get(placard, placard),
        score=text(row, "score"),
        link=f"{RESOURCE.format('2u2d-8jej')}?inpsection_id={inspection}",
        findings=tuple(_finding(r) for r in cited),
    )


def _finding(row: Row) -> Finding:
    critical = text(row, "critical").lower() == "true"
    return Finding(text(row, "description"), text(row, "code"), text(row, "violation_comment"), critical)


AGENCY = Agency(
    id="santa-clara-county",
    name="Santa Clara County Department of Environmental Health",
    area="Santa Clara County, California (San Jose)",
    state="CA",
    page_url="https://data.sccgov.org/d/2u2d-8jej",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
)
