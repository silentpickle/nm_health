# Copyright (c) 2026 nm_health contributors
"""Kentucky outside Louisville: each place's latest inspection and its follow-up, county by county."""

import sys
from collections import Counter
from collections.abc import Iterator
from datetime import date
from functools import partial
from pathlib import Path

import lxml.html
from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.cdp import SITE, Cells, Page, Session
from nm_health.agencies.collect import Row, Saver, SourceError, number, saved_rows, slugged, text, us_day
from nm_health.agencies.forms import words
from nm_health.agencies.not_food import KENTUCKY_FOOD_FORM, OTHER_NAMES
from nm_health.agencies.record import Agency, Finding, Visit, always
from nm_health.feed import today_utc
from nm_health.statuses import FIXES_OWED, GOOD, NO_GRADE, Doors, Meaning, State, status_table

LIST = "KYEnvPBL/VW_PUBLIC_EST_INSP/ShowVW_PUBLIC_EST_INSPTable.aspx"
LOUISVILLE = 56  # loaded from the city's own data, which has every inspection
COUNTIES = tuple(county for county in range(1, 121) if county != LOUISVILLE)  # by the alphabet
PAGER = "VW_PUBLIC_EST_INSPPagination"
PAGE = 500
FILE = "places"
LATEST, FOLLOW_UP = "LAST INSPECTION", "FOLLOW-UP"
KINDS = {LATEST: "Inspection", FOLLOW_UP: "Follow-up"}
MOST_OTHER_SHARE = 0.25  # more places left out than this means the food form was reworded
ENOUGH_TO_JUDGE = 100
SPILLED = '">'  # a name with quotation marks ends the script early, and its rest lands before the score
# 902 KAR 45:005: the score is 100 less the points for what was found. From 70 to 84 the lesser items are due in 30
# days; below 70 the state gives notice that it means to suspend the permit.
LEAST_GOOD, LEAST_OPEN = 85, 70
LETTERS = ("B", "C")  # some counties add a letter, at times to a high score with one serious violation: "97/C"
HIGH, MIDDLE, LOW, NO_SCORE = "85 or more", "70 to 84", "Below 70", "No score given"
STATUSES = status_table(
    {
        **{f"Grade {letter}": FIXES_OWED for letter in LETTERS},
        HIGH: GOOD,
        MIDDLE: FIXES_OWED,
        LOW: Meaning(State.FAILING, Doors.UNKNOWN),
        NO_SCORE: NO_GRADE,
    }
)


def fetch(saver: Saver, _since: date) -> None:
    """Save every county's list, which has no dates to ask by; a stopped fetch goes on if it's still that day."""
    today = today_utc().date()
    for county in COUNTIES:
        path = f"{LIST}?COUNTY={county}"
        ask = partial(_county, saver, path)
        forms.once(saver, f"{FILE}-{county:03d}-{today}.json", f"{SITE}/{path}", ask)


def _county(saver: Saver, path: str) -> list[Row]:
    session = Session(saver)
    page = session.press(session.open(path), f"{PAGER}$_PageSizeButton", {f"{PAGER}$_PageSize": str(PAGE)})
    rows = _rows(page)
    for _ in range(1, page.pages):
        page = session.press_picture(page, f"{PAGER}$_NextPage")
        rows += _rows(page)
    forms.expect_all(path, len(rows), page.total)
    return rows


def _rows(page: Page) -> list[Row]:
    county = int(page.url.rpartition("=")[2])
    return [{**_row(cells), "COUNTY": county} for cells in page.table("LAST INSPECTION DATE")]


def _row(cells: Cells) -> Row:
    found: Row = {heading: words(cell) for heading, cell in cells.items()}
    scored = {which: cells[f"{which} SCORE/GRADE"] for which in (LATEST, FOLLOW_UP)}
    scores = {f"{which} SCORE/GRADE": words(cell).rpartition(SPILLED)[2] for which, cell in scored.items()}
    return {**found, **scores, **{f"{which} CITED": _cited(cell) for which, cell in scored.items()}}


def _cited(cell: HtmlElement) -> list[str]:
    """What the pop-up over the score lists. The page holds it as a script, or spilled into the cell itself."""
    scripts = [str(link.get("onmouseover")) for link in cell.iter("a")]
    popups = [script.partition("<ul>")[2].partition("</ul>")[0] for script in scripts]
    lists = [cell, *(lxml.html.fromstring(f"<ul>{popup}</ul>") for popup in popups if popup)]
    return [words(item).replace("\\'", "'") for listed in lists for item in listed.iter("li")]


def read(folder: Path) -> Iterator[Visit]:
    """The latest inspection of each food place, and its follow-up when there was one."""
    rows = list(saved_rows(folder, FILE))
    _expect_mostly_food(rows)
    seen: Counter[str] = Counter()
    for row in rows:
        place = slugged(text(row, "NAME"), text(row, "ADDRESS"), text(row, "CITY"))
        seen[place] += 1  # a school and its kitchen, or a hotel and its pool, are listed apart under one name
        known = place if seen[place] == 1 else f"{place}-{seen[place]}"
        if _is_food(row):
            yield from (_visit(row, known, which) for which in (LATEST, FOLLOW_UP) if row[f"{which} DATE"])


def _is_food(row: Row) -> bool:
    """What was cited tells which program's form it was; with nothing cited, only some names tell."""
    cited = {*row[f"{LATEST} CITED"], *row[f"{FOLLOW_UP} CITED"]}
    return bool(cited & KENTUCKY_FOOD_FORM) if cited else not OTHER_NAMES.search(text(row, "NAME"))


def _expect_mostly_food(rows: list[Row]) -> None:
    others = sum(not _is_food(row) for row in rows)
    sys.stderr.write(f"kentucky: {others} of {len(rows)} places left out: pools, hotels, tattoo studios and the like\n")
    if len(rows) >= ENOUGH_TO_JUDGE and others > len(rows) * MOST_OTHER_SHARE:
        msg = f"kentucky: {others} of {len(rows)} places don't look like food places; has the form changed?"
        raise SourceError(msg)


def _result(score: float | None, letter: str) -> str:
    if score is None:
        return NO_SCORE
    if score < LEAST_OPEN:
        return LOW
    if letter in LETTERS:
        return f"Grade {letter}"
    return HIGH if score >= LEAST_GOOD else MIDDLE


def _visit(row: Row, place: str, which: str) -> Visit:
    on = us_day(row, f"{which} DATE")
    points, _, letter = text(row, f"{which} SCORE/GRADE").partition("/")
    score = number({"points": points}, "points")
    return Visit(
        id=f"{place}/{on}/{which}",
        place_id=place,
        name=text(row, "NAME"),
        address=text(row, "ADDRESS"),
        city=text(row, "CITY").title(),
        date=on,
        order=str((LATEST, FOLLOW_UP).index(which)),
        kind=KINDS[which],
        score="" if score is None else f"{score:g}",
        result=_result(score, letter),
        link=f"{SITE}/{LIST}?COUNTY={row['COUNTY']}",
        findings=tuple(Finding(item) for item in row[f"{which} CITED"]),
    )


AGENCY = Agency(
    id="kentucky",
    name="Kentucky local health departments",
    area="Kentucky outside Louisville",
    state="KY",
    page_url=f"{SITE}/{LIST}?COUNTY=34",
    statuses=STATUSES,
    undefined=tuple(f"Grade {letter}" for letter in LETTERS),
    fetch=fetch,
    read=read,
    rolls_off=always,  # a place's newer inspection takes the older one's place in the list
    caution=(
        "Only each place's latest inspection and its follow-up. The state's list doesn't show closures. It mixes in "
        "pools, hotels and other places without food; we leave out those we can tell, so a hotel here may serve none."
    ),
)
