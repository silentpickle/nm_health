# Copyright (c) 2026 nm_health contributors
"""Salt Lake County, Utah: every food place's inspections and violations, and the county's list of closures."""

import json
import math
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path

from nm_health.agencies import cdp
from nm_health.agencies.cdp import SITE, Cells, Page, Session, button, words
from nm_health.agencies.collect import Row, Saver, groups, saved_rows, slugged, text, us_day
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, NO_GRADE, Doors, Meaning, State, status_table

LIST = "UTEnvPbl/VW_EST_PUBLIC/ShowVW_EST_PUBLICTablePage.aspx"
FOOD = "Food Service"
PAGE = 100  # rows on each page of the list but the last
PLACES, CITED, CLOSURES = "places", "violations", "closures"
CRITICAL, OTHER = "Critical Violations", "Non-Critical Violations"
NO_RESULT, SHUT, REOPENED = "No overall result given", "Closed", "Reopened"
LAST_THAT_DAY = "~"  # sorts after an inspection of the same day, which is what closed or reopened the place
EVENTS = {SHUT: "Date Closed", REOPENED: "Date Reopened"}
STATUSES = status_table({NO_RESULT: NO_GRADE, SHUT: CLOSED, REOPENED: Meaning(State.NO_GRADE, Doors.OPEN)})


def fetch(saver: Saver, since: date) -> None:
    """Save the closures, then the inspections of every food place; an inspection's violations are asked for once."""
    session = Session(saver)
    page = session.open(LIST)
    closures = session.press(page, "Closedbut$_Button")
    _save(saver, CLOSURES, closures.url, [_words(cells) for cells in closures.table(EVENTS[SHUT])])
    page = session.press(page, "VW_EST_PUBLICSearchButton$_Button", {"CODE_DESCRIPTIONFilter": page.choice(FOOD)})
    pages = _pages(session, page)
    listed = [(page, cells) for page in pages for cells in page.table("Establishment Name")]
    cdp.expect_all(LIST, math.ceil(len(listed) / PAGE), len(pages))
    _save(saver, PLACES, page.url, [_place(session, page, cells, since) for page, cells in listed])


def _pages(session: Session, first: Page) -> list[Page]:
    """The whole list before any place on it: opening them takes hours, and the list may change meanwhile."""
    pages = [first]
    while len(pages) < first.pages:
        pages.append(session.press_picture(pages[-1], "VW_EST_PUBLICPagination$_NextPage"))
    return pages


def _save(saver: Saver, name: str, source: str, rows: list[Row]) -> None:
    saver.keep(json.dumps(rows).encode(), f"{name}-all.json", source)


def _words(cells: Cells) -> Row:
    return {heading: words(cell) for heading, cell in cells.items() if heading}


def _place(session: Session, listed: Page, cells: Cells, since: date) -> Row:
    place = _words(cells)
    history = session.press(listed, button(cells["Click to See Inspections"]))
    facts = history.facts()
    cdp.expect(facts.get("Name", ""), place["Establishment Name"])
    recent = [row for row in history.table("Inspection Type") if us_day(_words(row), "Date") >= since.isoformat()]
    for row in recent:
        _save_violations(session, history, row, _key(place, _words(row)))
    return {**place, "City/State/ZIP": facts["City/State/ZIP"], "Visits": [_words(row) for row in recent]}


def _save_violations(session: Session, history: Page, row: Cells, key: str) -> None:
    """The violations cited; not asked for when the county counts none."""
    inspection = _words(row)
    if not inspection[CRITICAL] and not inspection[OTHER]:
        return

    def ask() -> list[Row]:
        page = session.press(history, button(row[""]))
        cdp.expect(page.facts()["Inspection Date"], inspection["Date"])
        return [{**_words(cells), "Key": key} for cells in page.table("Observed Violations")]

    cdp.once(session.saver, f"{CITED}-{key}.json", f"{SITE}/{LIST}", ask)


def _place_id(place: Row) -> str:
    return slugged(text(place, "Establishment Name"), text(place, "Address"))


def _key(place: Row, inspection: Row) -> str:
    """The county shows no number for an inspection, so all it does show."""
    shown = (text(inspection, column) for column in ("Inspection Type", "Score", CRITICAL, OTHER))
    return f"{us_day(inspection, 'Date')}-{slugged(_place_id(place), *shown)}"


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection, and one per closing or reopening of a food place."""
    cited = groups(saved_rows(folder, CITED), "Key")
    places = {_place_id(place): place for place in saved_rows(folder, PLACES)}
    for place in places.values():
        inspections = {_key(place, inspection): inspection for inspection in place["Visits"]}
        yield from (_visit(place, row, key, cited.get((key,), [])) for key, row in inspections.items())
    for row in saved_rows(folder, CLOSURES):  # it lists pools too
        if _place_id(row) in places:
            yield from (_closure(places[_place_id(row)], row, event) for event in EVENTS if row[EVENTS[event]])


def _visit(place: Row, inspection: Row, key: str, cited: list[Row]) -> Visit:
    return replace(
        _event(place, key, us_day(inspection, "Date"), NO_RESULT),
        kind=text(inspection, "Inspection Type").partition(" - ")[2],
        score=text(inspection, "Score"),
        findings=tuple(_finding(row) for row in cited),
    )


def _closure(place: Row, row: Row, event: str) -> Visit:
    on = us_day(row, EVENTS[event])
    return replace(_event(place, f"{on}-{_place_id(place)}-{event}", on, event), order=LAST_THAT_DAY)


def _event(place: Row, visit_id: str, on: str, result: str) -> Visit:
    return Visit(
        id=visit_id,
        place_id=_place_id(place),
        name=text(place, "Establishment Name"),
        address=text(place, "Address"),
        city=text(place, "City").title(),
        zip=text(place, "City/State/ZIP").rpartition(" ")[2],
        date=on,
        result=result,
        link=f"{SITE}/{LIST}",
    )


def _finding(row: Row) -> Finding:
    rule, code = (text(row, column).rstrip("* ") for column in ("PHR", "Code"))  # the stars mark a critical one again
    return Finding(rule, code, text(row, "Observed Violations"), serious=row["Critical"] == "Yes")


AGENCY = Agency(
    id="salt-lake-county",
    name="Salt Lake County Health Department",
    area="Salt Lake County, Utah",
    page_url="https://www.saltlakecounty.gov/health/inspection/",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "The score counts points for violations, so lower is better, and the county gives no pass or fail. It lists a "
        "closure for six months, or for two weeks once the place has reopened."
    ),
)
