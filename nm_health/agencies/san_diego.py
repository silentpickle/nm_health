# Copyright (c) 2026 nm_health contributors
"""San Diego County (SD Food Info): one search that lists every place with all its inspections, page by page."""

import json
import math
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, GOOD, NO_GRADE, Doors, Meaning, State, status_table

SITE = "https://www.sdfoodinfo.org/restaurants"
SEARCH = f"{SITE}/search.htm"
CENTER = {"lat": "32.715736", "lng": "-117.161087"}  # the search wants a point, and lists nearest first
PAGE_SIZES = (1000, 900, 700)  # the next is tried when places at equal distance fell between two pages
PAUSE_SECONDS = 2.0
TIMEOUT_SECONDS = 240  # a page of 1,000 takes about 50 seconds
PAGE = "page"
HOMES = ("Cottage Food", "Home Kitchen")  # types that are private people's homes
PLACE_FIELDS = ("business_id", "business_type", "name", "address", "city", "zip", "lat", "long")
INSPECTION_FIELDS = ("inspection_id", "type", "score", "grade", "completed_date", "status")
VIOLATION_FIELDS = ("violation", "violation_accela", "major_violation")
NUMBERED = re.compile(r"(\d+[a-z]?)\. (.+)")
TOWN = re.compile(r", [^,]*, CA [\d-]*$")  # the address repeats the town and zip
UNSCORED = "0"
COMPLETE, SHUT, REOPENED, SELF_SHUT, NO_ACCESS = (
    "Complete",
    "Ordered Closed",
    "Approved to Reopen",
    "Self Closed",
    "No Access",
)
# The county's grades: https://www.sandiegocounty.gov/content/sdc/deh/fhd/ffis/intro.html
# Its results: http://www.sandiegocounty.gov/deh/fhd/ffis/insp_result/ (one page per word)
STATUSES = status_table(
    {
        "A": GOOD,
        "B": Meaning(State.FIXES_OWED, Doors.UNKNOWN),  # "needs improvement"
        "C": Meaning(State.FAILING, Doors.UNKNOWN),  # "a failing grade", which isn't said to close the place
        SHUT: CLOSED,
        REOPENED: Meaning(State.NO_GRADE, Doors.OPEN),  # what closed it is fixed; not a pass
        SELF_SHUT: Meaning(State.NO_GRADE, Doors.CLOSED),  # shut by its own choice when the inspector came
        NO_ACCESS: NO_GRADE,
        COMPLETE: NO_GRADE,
    }
)
# What the site shows last on one day: a grade over an unscored visit, a closing over both, a reopening over all.
PLAIN, GRADED, SELF_CLOSING, CLOSING, REOPENING = "01234"
DAY_ORDER = {SELF_SHUT: SELF_CLOSING, SHUT: CLOSING, REOPENED: REOPENING}
Session = forms.Session[Page]


def fetch(saver: Saver, since: date) -> None:
    """Page through every place, with another page size if some were missed."""
    saver.pause_seconds = max(saver.pause_seconds, PAUSE_SECONDS)
    saver.timeout_seconds = max(saver.timeout_seconds, TIMEOUT_SECONDS)
    session = Session(saver, saver.user_agent, Page)
    day = today_utc().date()
    seen: set[str] = set()
    for size in PAGE_SIZES:
        total = _walk(session, size, f"{PAGE}-{day}-{since}-{size}", since, seen)
        if len(seen) >= total:
            return
    msg = f"{SEARCH}: found {len(seen)} different places and the site says {total}"
    raise SourceError(msg)


def _walk(session: Session, size: int, name: str, since: date, seen: set[str]) -> int:
    """Every page of one size; adds the places seen and returns how many the site says there are."""
    number, pages, total = 1, 1, 0
    while number <= pages:
        head, *places = _page(session, size, number, name, since)
        total = head["total"]
        pages = math.ceil(total / size)
        seen.update(place["business_id"] for place in places)
        number += 1
    return total


def _page(session: Session, size: int, number: int, name: str, since: date) -> list[Row]:
    def ask() -> list[Row]:
        form = {"name": "", "page_number": str(number), "page_count": str(size), **CENTER}
        return _kept(session.ask(SEARCH, form, _expect_json), since)

    return forms.once(session.saver, f"{name}-{number:03d}.json", SEARCH, ask)


def _expect_json(page: Page) -> None:
    if not page.body.lstrip().startswith(b"{"):
        msg = f"{page.url}: not the list of places"
        raise WrongPageError(msg)


def _kept(page: Page, since: date) -> list[Row]:
    """The count, then each place: all we publish of it, or only its number."""
    answer = json.loads(page.body)
    if "total_count" not in answer or "result" not in answer:
        msg = f"{page.url}: no count or no list of places"
        raise SourceError(msg)
    return [{"total": int(answer["total_count"])}, *(_kept_place(row, since) for row in answer["result"])]


def _kept_place(row: Row, since: date) -> Row:
    """Named fields only, so no phone number is saved; nothing but the number of a home or an idle place."""
    recent = [i for i in row.get("inspections") or () if text(i, "completed_date") >= since.isoformat()]
    if not recent or any(home in text(row, "business_type") for home in HOMES):
        return {"business_id": row["business_id"]}
    place = {field: row.get(field) for field in PLACE_FIELDS}
    return {**place, "inspections": [_kept_inspection(i) for i in recent]}


def _kept_inspection(row: Row) -> Row:
    cited = [{field: v.get(field) for field in VIOLATION_FIELDS} for v in row.get("violations") or ()]
    return {**{field: row.get(field) for field in INSPECTION_FIELDS}, "violations": cited}


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection; a place listed on two pages is read once."""
    places = {row["business_id"]: row for row in saved_rows(folder, PAGE) if "inspections" in row}
    for place in places.values():
        yield from (_visit(place, row) for row in place["inspections"] if _inspected(row))


def _inspected(row: Row) -> bool:
    """A visit that got no access and cited nothing isn't an inspection."""
    return text(row, "status") != NO_ACCESS or bool(row["violations"])


def _visit(place: Row, row: Row) -> Visit:
    status, grade, score = text(row, "status"), text(row, "grade"), text(row, "score")
    graded = status == COMPLETE and grade != ""
    number = text(place, "business_id")
    return Visit(
        id=text(row, "inspection_id"),
        place_id=number,
        name=text(place, "name"),
        address=TOWN.sub("", text(place, "address")),
        city=text(place, "city").title(),
        zip=text(place, "zip"),
        lat=_point(place, "lat"),
        lng=_point(place, "long"),
        date=text(row, "completed_date"),
        order=GRADED if graded else DAY_ORDER.get(status, PLAIN),
        kind=text(row, "type"),
        result=grade if graded else status,
        score="" if score == UNSCORED else score,
        link=f"{SITE}/restaurant_detail.htm?business_id={number}",
        findings=tuple(_finding(v) for v in row["violations"]),
    )


def _point(row: Row, column: str) -> float | None:
    value = text(row, column)
    return float(value) if value and float(value) else None


def _finding(row: Row) -> Finding:
    cited = text(row, "violation_accela") or text(row, "violation")
    numbered = NUMBERED.fullmatch(cited)
    code, rule = numbered.groups() if numbered else ("", cited)
    return Finding(rule, code, serious=text(row, "major_violation") == "Y")


AGENCY = Agency(
    id="san-diego-county",
    name="San Diego County Department of Environmental Health and Quality",
    area="San Diego County, California",
    state="CA",
    page_url=f"{SITE}/list_restaurants.html",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "Reports list violations without the inspector's notes. A closing order may cover only part of a business. "
        "Home kitchens and cottage food businesses are left out."
    ),
)
