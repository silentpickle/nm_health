# Copyright (c) 2026 nm_health contributors
"""Omaha (Douglas County, Nebraska): a letter for each routine inspection, with the county's own report linked."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Visit
from nm_health.statuses import CLOSED, FAILING, FIXES_OWED, GOOD, NO_GRADE, status_table

SITE = "https://www.douglascountyfoodinspections.com"
LAYER = "https://services.arcgis.com/pDAi2YK0L0QxVJHj/arcgis/rest/services/Restaurant_Inspections/FeatureServer/14"
FILE = "inspections"
# The layer's Score, Status and Match_ columns say how well the address matched the map, not how the inspection went.
COLUMNS = (
    "inspection_id,inspection_date,permit_number,firm_number,est_name,est_address,address_2,est_city,est_zip,rating,"
    "downloadDetailsUrl"
)
NO_RATING = "No rating given"
# https://www.douglascountyfoodinspections.com/ratings-explained.html: A to D by the count of violations at a routine
# inspection; F is a closure.
STATUSES = status_table(
    {
        "A": GOOD,
        "B": GOOD,
        "C": FIXES_OWED,
        "D": FAILING,
        "F": CLOSED,
        "NA": NO_GRADE,
        "-": NO_GRADE,
        NO_RATING: NO_GRADE,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date, except those of a permit the county rejected (its own test entry)."""
    where = f"inspection_date >= DATE '{since}' AND (permit_status IS NULL OR permit_status <> 'rejected')"
    save_arcgis(saver, LAYER, FILE, columns=COLUMNS, where=where)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row."""
    yield from map(_visit, saved_rows(folder, FILE))


def _visit(row: Row) -> Visit:
    point = row.get("geometry") or {}
    inspection = text(row, "inspection_id")
    return Visit(
        id=inspection,
        place_id=str(row["firm_number"] or text(row, "permit_number")),  # some permit numbers are on two places
        name=text(row, "est_name"),
        address=f"{text(row, 'est_address')} {text(row, 'address_2')}".strip(),
        city=text(row, "est_city").title(),
        zip=text(row, "est_zip"),
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=text(row, "inspection_date"),
        order=inspection.zfill(len("0000000")),
        result=text(row, "rating") or NO_RATING,
        link=text(row, "downloadDetailsUrl"),
    )


AGENCY = Agency(
    id="omaha",
    name="Douglas County Health Department",
    area="Omaha and Douglas County, Nebraska",
    state="NE",
    page_url=f"{SITE}/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "Only routine inspections get a letter; follow-ups mostly have none. The county says F means closed, and "
        "doesn't say when a place reopened. The violations are in each inspection's linked report."
    ),
)
