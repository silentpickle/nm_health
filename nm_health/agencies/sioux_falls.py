# Copyright (c) 2026 nm_health contributors
"""Sioux Falls, South Dakota: the two newest scores of each place, with their violations."""

from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, epoch_day, groups, number, save_arcgis, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import GOOD, Doors, Meaning, State, status_table

SERVICE = "https://gis.siouxfalls.gov/arcgis/rest/services/Data/Safety/MapServer"
SITES = {"restaurants": 17, "groceries": 18}
CITED = {"restaurant-violations": 20, "grocery-violations": 19}
NEWEST_TWO = ("1", "2")
LOWEST_PASS = 80
PASSED, BELOW = "80 or more", "Below 80"
STATUSES = status_table({PASSED: GOOD, BELOW: Meaning(State.FAILING, Doors.UNKNOWN)})


def fetch(saver: Saver, _since: date) -> None:
    """Save every site and violation the city has up; it keeps two inspections a site."""
    columns = "SITE_INV,SITE_NAME,SITE_TYPE_DESC,FULL_ADDRESS,INSP_DATE1,INSP_DATE2,SCORE1,SCORE2,CONTROL1,CONTROL2"
    for name, layer in SITES.items():
        save_arcgis(saver, f"{SERVICE}/{layer}", name, columns=columns)
    for name, layer in CITED.items():
        save_arcgis(saver, f"{SERVICE}/{layer}", name, columns="CONTROL,CRITICAL,VIOLATION,DESCRIPTION,TXT_VCODE")


def read(folder: Path) -> Iterator[Visit]:
    """Two visits a site, or one if it has had only one."""
    cited = groups((row for name in CITED for row in saved_rows(folder, name)), "CONTROL")
    for name, layer in SITES.items():
        scored = ((row, which) for row in saved_rows(folder, name) for which in NEWEST_TWO if _has_score(row, which))
        for row, which in scored:
            yield _visit(row, which, layer, cited.get((text(row, f"CONTROL{which}"),), []))


def _has_score(row: Row, which: str) -> bool:
    return bool(number(row, f"CONTROL{which}") and text(row, f"SCORE{which}"))


def _visit(row: Row, which: str, layer: int, cited: list[Row]) -> Visit:
    point = row.get("geometry") or {}
    control, score, site = f"{row[f'CONTROL{which}']:.0f}", float(row[f"SCORE{which}"]), text(row, "SITE_INV")
    return Visit(
        id=control,
        place_id=site,
        name=text(row, "SITE_NAME"),
        address=text(row, "FULL_ADDRESS"),
        city="Sioux Falls",
        lat=number(point, "y"),
        lng=number(point, "x"),
        date=epoch_day(row, f"INSP_DATE{which}"),
        order=control,
        score=f"{score:g}",
        result=PASSED if score >= LOWEST_PASS else BELOW,
        link=f"{SERVICE}/{layer}/query?where=SITE_INV=%27{site}%27&outFields=*&f=pjson",
        findings=tuple(_finding(v) for v in cited),
    )


def _finding(row: Row) -> Finding:
    serious = text(row, "CRITICAL") == "Y"
    return Finding(text(row, "VIOLATION"), text(row, "TXT_VCODE"), text(row, "DESCRIPTION"), serious=serious)


AGENCY = Agency(
    id="sioux-falls",
    name="City of Sioux Falls Health Department",
    area="Sioux Falls, South Dakota",
    state="SD",
    page_url="https://www.siouxfalls.gov/government/departments/inspections-food-service",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution="The city publishes only each place's two newest scores, and no closures. 80 passes; below it is re-inspected.",
)
