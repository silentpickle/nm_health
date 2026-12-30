# Copyright (c) 2026 nm_health contributors
"""Boulder County, Colorado: a rating for each inspection, one row per comment."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, groups, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, GOOD, Doors, Meaning, State, status_table

RESOURCE = "https://data.colorado.gov/resource/6ytb-f2cq.json"
FILE = "comments"
COLUMNS = "business_id,name,address,b1_situs_city,b1_situs_zip,rec_date,score,result,g6_act_typ,comment,location"
STATUSES = status_table(
    {
        "Pass": GOOD,
        "Reinspection Required": Meaning(State.FAILING, Doors.UNKNOWN),
        "Closure": CLOSED,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save rows since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"rec_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per place, moment, kind and rating."""
    keys = ("business_id", "rec_date", "g6_act_typ", "result")
    for key, rows in groups(saved_rows(folder, FILE), *keys).items():
        yield _visit("/".join(key), rows)


def _visit(visit_id: str, rows: list[Row]) -> Visit:
    row = rows[0]
    lng, lat = (row.get("location") or {}).get("coordinates") or (None, None)
    place = text(row, "business_id")
    return Visit(
        id=visit_id,
        place_id=place,
        name=text(row, "name"),
        address=text(row, "address"),
        city=text(row, "b1_situs_city").title(),
        zip=text(row, "b1_situs_zip").rstrip("-"),
        lat=number({"lat": lat}, "lat"),
        lng=number({"lng": lng}, "lng"),
        date=day(row, "rec_date"),
        order=text(row, "rec_date"),
        kind=text(row, "g6_act_typ"),
        score=text(row, "score"),
        result=text(row, "result"),
        link=f"{RESOURCE}?business_id={place}",
        findings=tuple(Finding(words) for words in dict.fromkeys(text(r, "comment") for r in rows)),
    )


AGENCY = Agency(
    id="boulder-county",
    name="Boulder County Public Health",
    area="Boulder County, Colorado",
    state="CO",
    page_url="https://bouldercounty.gov/families/food/restaurant-inspection-data/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="Points count against a place, so 0 is the best score. The county's data stops in September 2026.",
)
