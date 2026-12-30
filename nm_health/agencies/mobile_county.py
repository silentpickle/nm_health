# Copyright (c) 2026 nm_health contributors
"""Mobile County, Alabama: up to four dated scores for each place."""

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, number, save_arcgis, saved_rows, slugged, text, us_day
from nm_health.agencies.record import Agency, Visit
from nm_health.statuses import GOOD, Doors, Meaning, State, status_table

LAYER = "https://services5.arcgis.com/iTkvnIp1V0G8Aliu/arcgis/rest/services/Inspections_Geocoded/FeatureServer/0"
FILE = "places"
SCORES = ("USER_F1", "USER_F2", "USER_F3", "USER_F4")
DATED_SCORE = re.compile(r"(\d+/\d+/\d{4}): Score (\d+)")  # the layer has no other date
# https://www.alabamapublichealth.gov/foodscores/system.html, best first
BANDS = ((85, "85 to 100"), (70, "70 to 84"), (60, "60 to 69"), (0, "Below 60"))
STATUSES = status_table(
    {
        "85 to 100": GOOD,
        "70 to 84": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        "60 to 69": Meaning(State.FAILING, Doors.UNKNOWN),
        "Below 60": Meaning(State.FAILING, Doors.UNKNOWN),
    }
)


def fetch(saver: Saver, _since: date) -> None:
    """Save every place."""
    about = "USER_EstablishmentName,USER_EstablishmentStreetAddress,USER_EstablishmentZip"
    save_arcgis(saver, LAYER, FILE, columns=f"{about},{','.join(SCORES)}")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per dated score."""
    cells = ((row, text(row, column)) for row in saved_rows(folder, FILE) for column in SCORES)
    found = ((row, DATED_SCORE.fullmatch(cell)) for row, cell in cells)
    yield from (_visit(row, score[1], int(score[2])) for row, score in found if score)


def _visit(row: Row, on: str, score: int) -> Visit:
    point = row.get("geometry") or {}
    name, address = text(row, "USER_EstablishmentName"), text(row, "USER_EstablishmentStreetAddress")
    place = slugged(name, address)
    return Visit(
        id=f"{place}/{on}/{score}",
        place_id=place,
        name=name,
        address=address,
        city="Mobile County",
        zip=text(row, "USER_EstablishmentZip"),
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=us_day({"on": on}, "on"),
        score=str(score),
        result=next(words for lowest, words in BANDS if score >= lowest),
        link=f"{LAYER}/query?where=ObjectID={row['ObjectID']}&outFields=*&f=html",
    )


AGENCY = Agency(
    id="mobile-county",
    name="Mobile County Health Department",
    area="Mobile County, Alabama",
    state="AL",
    page_url="https://mchd.org/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "The county publishes scores only: no violations and no closures. The state's rule closes a place that scores "
        "below 60, but the data doesn't say when a place shut or reopened."
    ),
)
