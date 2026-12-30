# Copyright (c) 2026 nm_health contributors
"""North Carolina: the state's own file of every county's inspections, with a score and a letter grade."""

import csv
import io
from collections.abc import Iterator
from datetime import date
from functools import partial
from pathlib import Path

from nm_health.agencies import forms
from nm_health.agencies.cdp import SITE, US_DATE, Session
from nm_health.agencies.collect import Row, Saver, number, saved_rows, text, us_day
from nm_health.agencies.record import Agency, Visit
from nm_health.feed import today_utc
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

LIST = "NCENVPBL/ESTABLISHMENT/ShowESTABLISHMENTTablePage.aspx"
COUNTIES = range(1, 101)  # by the alphabet
FILE = "inspections"
COLUMNS = (
    "Inspection Date",
    "Grade",
    "Final Score",
    "Premises Name",
    "Premise Address 1",
    "Premise Address 2",
    "Premise City",
    "Premise ZIP",
    "State ID#",
)
NAMED_TYPE, NUMBERED_TYPE = "Establishment Type", "ID"  # a short file says "1 - Restaurant", a long one 1
# Restaurants, food stands, mobile food, carts, school and institution kitchens, limited food, commissaries and meat
# markets. The rest are pools, lodging, camps, child care, tattoo artists and buildings.
FOOD_TYPES = frozenset({"1", "2", "3", "4", "5", "6", "9", "11", "12", "14", "15", "16", "30"})
NO_RESULT, NOT_GRADED = "No grade given", "N/A"
BELOW_C, LEAST_C = "Below 70", 70
# 15A NCAC 18A .2662: A is 90 or more, B 80, C 70. Below that the permit is to be revoked at once, but the file doesn't
# say when one has been.
STATUSES = status_table(
    {
        "A": GOOD,
        "B": Meaning(State.FIXES_OWED, Doors.OPEN),
        "C": Meaning(State.FAILING, Doors.OPEN),
        BELOW_C: Meaning(State.FAILING, Doors.UNKNOWN),
        NOT_GRADED: NO_GRADE,
        NO_RESULT: NO_GRADE,
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save each county's inspections since the date; a stopped fetch goes on where it was if it's still that day."""
    today = today_utc().date()
    dates = {
        "INSPECTION_DATEFromFilter": since.strftime(US_DATE),
        "INSPECTION_DATEToFilter": today.strftime(US_DATE),
    }
    for county in COUNTIES:
        path = f"{LIST}?ESTTST_CTY={county}"
        ask = partial(_county, saver, path, dates)
        forms.once(saver, f"{FILE}-{county:03d}-{today}.json", f"{SITE}/{path}", ask)


def _county(saver: Saver, path: str, dates: dict[str, str]) -> list[Row]:
    session = Session(saver)
    listed = session.press(session.open(path), "FilterButton$_Button", dates)
    if not listed.total:
        return []
    rows = _rows(session.press_picture(listed, "CSVButton1").body)
    forms.expect_all(path, len(rows), listed.total)
    return rows


def _rows(file: bytes) -> list[Row]:
    """The file's rows without the inspectors' numbers."""
    return [
        {**{column: row[column] for column in COLUMNS}, "Type": _type(row)}
        for row in csv.DictReader(io.StringIO(file.decode("utf-8-sig"), newline=""))
    ]


def _type(row: Row) -> str:
    return text(row, NUMBERED_TYPE) or text(row, NAMED_TYPE).partition(" ")[0]


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection of a place that serves or sells food; the state's file repeats a few rows."""
    visits = (_visit(row) for row in saved_rows(folder, FILE) if row["Type"] in FOOD_TYPES)
    yield from {visit.id: visit for visit in visits}.values()


def _day(row: Row) -> str:
    return us_day({"day": text(row, "Inspection Date").partition(" ")[0]}, "day")


def _result(row: Row) -> str:
    score = number(row, "Final Score")
    if score is not None and score < LEAST_C:
        return BELOW_C
    return text(row, "Grade") or NO_RESULT


def _visit(row: Row) -> Visit:
    place = text(row, "State ID#")
    score = number(row, "Final Score")
    shown = "" if score is None else f"{score:g}"
    return Visit(
        id=f"{place}/{_day(row)}/{shown}",
        place_id=place,
        name=text(row, "Premises Name"),
        address=f"{text(row, 'Premise Address 1')} {text(row, 'Premise Address 2')}".strip(),
        city=text(row, "Premise City").title(),
        zip=text(row, "Premise ZIP"),
        date=_day(row),
        score=shown,
        result=_result(row),
        link=f"{SITE}/{LIST}?ESTTST_CTY={int(place[1:4])}",
    )


AGENCY = Agency(
    id="north-carolina",
    name="North Carolina county health departments",
    area="North Carolina",
    state="NC",
    page_url=f"{SITE}/{LIST}?ESTTST_CTY=60",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "Scores and grades only: the violations are on the state's own page for each inspection. A place that scores "
        "below 70 is to lose its permit at once, but the state's file doesn't show closures."
    ),
)
