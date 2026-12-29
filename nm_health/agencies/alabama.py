# Copyright (c) 2026 nm_health contributors
"""Alabama: each place's latest score from the state's search, and the state's list of closings.

The search gives no place number, violations or earlier inspections, so a place is known by name and address.
"""

import json
import re
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from functools import partial
from pathlib import Path
from urllib.error import HTTPError

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, slugged, text, us_day
from nm_health.agencies.forms import Form, Page, WrongPageError, lines, words
from nm_health.agencies.record import Agency, Finding, Visit, always
from nm_health.feed import today_utc
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

SEARCH_URL = "https://foodscores.state.al.us/"
CLOSINGS_URL = "https://www.alabamapublichealth.gov/foodsafety/closings.html"
PAUSE_SECONDS = 2.0
COUNTIES = range(1, 68)  # the form's numbers for the 67 counties, by name
OWN_AGENCIES = (37, 49)  # Jefferson and Mobile counties inspect for themselves
NO_MATCH_STATUS = 500  # what the site answers when a search finds nothing
FIELD = "ctl00$ContentPlaceHolder1$"
COUNTY_FIELD, TYPE_FIELD = f"{FIELD}DrpCnty", f"{FIELD}DrpEstdType"
EVERY_TYPE, CAMPS = "All", "Camp"  # every other type the form offers is food
TOTAL = "//span[@id='ctl00_ContentPlaceHolder1_LblRecordNumber']"
LISTED = "//table[@id='ctl00_ContentPlaceHolder1_DtList']//span[substring(@id, string-length(@id) - 6) = '_LblEst']"
COLUMNS = {
    "LblEst": "Name",
    "LnkAdd": "Address",
    "Label1": "City",
    "Label2": "Zip",
    "LblScore": "Score",
    "LblInDt": "Inspected",
}
FOOD_HEADING = "Food Establishments"
PURPOSE = "Purpose:"
TOP_LINK = "back to top"
US_DATE = re.compile(r"\d{1,2}/\d{1,2}/\d{4}")
CITY_LINE = re.compile(r"(?P<city>.+?),? AL\b,? ?(?P<zip>[\d-]*)")
ZIP_DIGITS = 5
COUNTY_FILES, CLOSING_FILES = "county", "closings"
UNITS = ("ste", "suite", "unit")  # what follows is left out when addresses are compared
LEFT_OUT_OF_NAMES = ("inc", "llc", "the")
SHORT = {
    "alabama": "al",
    "avenue": "ave",
    "boulevard": "blvd",
    "circle": "cir",
    "county": "co",
    "drive": "dr",
    "east": "e",
    "highway": "hwy",
    "lane": "ln",
    "north": "n",
    "parkway": "pkwy",
    "place": "pl",
    "road": "rd",
    "south": "s",
    "street": "st",
    "west": "w",
}

# The words for each score are close to the search page's own, under "Scoring System".
SATISFACTORY = "Satisfactory compliance"
FOLLOW_UP = "Follow-up inspection required within 60 days"
REINSPECTION = "Follow-up and reinspection required within 48 hours"
BELOW_60 = "Scored below 60"
BANDS = ((85, SATISFACTORY), (70, FOLLOW_UP), (60, REINSPECTION), (0, BELOW_60))
NO_RESULT = "No overall result given"
CLOSING = "Establishment closing"  # the heading of the state's list
STATUSES = status_table(
    {
        SATISFACTORY: GOOD,
        FOLLOW_UP: Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        REINSPECTION: Meaning(State.FAILING, Doors.UNKNOWN),
        BELOW_60: Meaning(State.FAILING, Doors.UNKNOWN),  # the rule closes it, but a score doesn't say it shut
        CLOSING: Meaning(State.CLOSED, Doors.CLOSED),
        NO_RESULT: NO_GRADE,
    }
)


class Session(forms.Session[Page]):
    """A visitor who gets an empty page, not an error, for a search the site answers with its error status."""

    def _send(self, url: str, form: bytes | None) -> Page:
        try:
            return super()._send(url, form)
        except HTTPError as error:
            if error.code != NO_MATCH_STATUS:
                raise
        return Page(url, b"")


def fetch(saver: Saver, _since: date) -> None:
    """Save every county's food places, and the food closings. The search has no dates to choose from."""
    session = Session(replace(saver, pause_seconds=PAUSE_SECONDS), saver.user_agent, Page)
    today = today_utc().date()
    blank = session.ask(SEARCH_URL, check=_expect_form)
    for county in (county for county in COUNTIES if county not in OWN_AGENCIES):
        name = f"{COUNTY_FILES}-{county:02d}-{today}.json"
        forms.once(saver, name, SEARCH_URL, partial(_county, session, blank, county))
    name = f"{CLOSING_FILES}-{today}.json"
    closings = forms.once(saver, name, CLOSINGS_URL, lambda: _closings(session))
    undated = sum(not row["Date"] for row in closings)
    sys.stderr.write(f"alabama: {undated} closing(s) with no date can't be shown\n")


def _expect_form(page: Page) -> None:
    if not page.body or not page.tree.xpath(f"//select[@name='{COUNTY_FIELD}']"):
        msg = f"{page.url}: not the search page"
        raise WrongPageError(msg)


def _county(session: Session, blank: Page, county: int) -> list[Row]:
    """The county's places without its camps, which are inspected as camps and not for their food."""
    every = _search(session, blank, county, EVERY_TYPE)
    camps = _search(session, blank, county, CAMPS)
    return [row for row in every if row not in camps]


def _search(session: Session, blank: Page, county: int, kind: str) -> list[Row]:
    typed = {f"{FIELD}TxtEstdNm": "", f"{FIELD}txtCity": "", TYPE_FIELD: kind, COUNTY_FIELD: str(county)}
    form = {**blank.filled(), **typed, f"{FIELD}BtnSearch.x": "10", f"{FIELD}BtnSearch.y": "10"}
    page = session.ask(blank.url, form, lambda shown: _expect_answer(shown, form))
    if not page.body:
        return []
    rows = [_row(name) for name in page.tree.xpath(LISTED)]
    total = int(words(page.tree.xpath(TOTAL)[0]).split()[-1].replace(",", ""))
    forms.expect_all(f"{SEARCH_URL} county {county}, type {kind}", len(rows), total)
    return rows


def _expect_answer(page: Page, form: Form) -> None:
    """Only the camp search may find nothing: every county has places."""
    if not page.body and form[TYPE_FIELD] == CAMPS:
        return
    asked = (form[COUNTY_FIELD], form[TYPE_FIELD])
    if not page.body or not page.tree.xpath(TOTAL):
        msg = f"{page.url}: no list for county and type {asked}"
        raise WrongPageError(msg)
    shown = page.filled()
    if (shown.get(COUNTY_FIELD), shown.get(TYPE_FIELD)) != asked:
        msg = f"{page.url}: asked for county and type {asked} and was shown another"
        raise WrongPageError(msg)


def _row(name: HtmlElement) -> Row:
    """One place: its name, address, and latest score and date."""
    [cell] = name.xpath("ancestor::td[1]")
    printed = {part.get("id").rsplit("_", 1)[-1]: words(part) for part in cell.xpath(".//*[@id]")}
    missing = COLUMNS.keys() - printed.keys()
    if missing:
        msg = f"{SEARCH_URL}: a row lacks {sorted(missing)}"
        raise SourceError(msg)
    return {column: printed[part] for part, column in COLUMNS.items()}


def _closings(session: Session) -> list[Row]:
    """The food section of the state's list; its lodging and body art sections are left out."""
    page = session.ask(CLOSINGS_URL, check=_expect_closings)
    [heading] = _food_heading(page)
    rows: list[Row] = []
    purposes = 0
    for part in _section(heading):
        printed = lines(part)
        purposes += sum(line.startswith(PURPOSE) for line in printed)
        if part.tag == "p" and printed != [TOP_LINK]:
            rows.append(_closing(printed))
    forms.expect_all(CLOSINGS_URL, len(rows), purposes)
    if not rows:
        msg = f"{CLOSINGS_URL}: no food entries"
        raise SourceError(msg)
    return rows


def _food_heading(page: Page) -> list[HtmlElement]:
    return list(page.tree.xpath(f"//h2[normalize-space()='{FOOD_HEADING}']"))


def _expect_closings(page: Page) -> None:
    if not page.body or not _food_heading(page):
        msg = f"{page.url}: not the list of closings"
        raise WrongPageError(msg)


def _section(heading: HtmlElement) -> Iterator[HtmlElement]:
    """What follows the heading, up to the next section's anchor or heading."""
    for part in heading.itersiblings():
        if part.tag in ("a", "h2"):
            return
        yield part


def _closing(printed: list[str]) -> Row:
    """Name, street lines, "City, AL zip", the day when given, and the purpose."""
    starts = [n for n, line in enumerate(printed) if line.startswith(PURPOSE)]
    before = printed[: starts[0]] if len(starts) == 1 else []
    day = before.pop() if before and US_DATE.fullmatch(before[-1]) else ""
    where = CITY_LINE.fullmatch(before[-1]) if len(before) > 1 else None
    if not where:
        msg = f"{CLOSINGS_URL}: can't read the entry {printed}"
        raise SourceError(msg)
    street = ", ".join(before[1:-1])
    purpose = " ".join(printed[starts[0] :])
    return {"Name": before[0], "Address": street, "City": where["city"], "Zip": where["zip"], "Date": day} | {
        "Purpose": purpose
    }


def read(folder: Path) -> Iterator[Visit]:
    """One visit per place's latest score, and one per dated closing."""
    scored = list(_scored(folder))
    yield from scored
    yield from _closed(folder, scored)


def _distinct(rows: Iterator[Row]) -> list[Row]:
    """Each different row once, always in the same order."""
    different = {json.dumps(row, sort_keys=True): row for row in rows}
    return [different[key] for key in sorted(different)]


def _numbered(ids: dict[str, int], visit_id: str) -> str:
    """The id, with a number on the second and later of the same: two places printed alike."""
    ids[visit_id] = ids.get(visit_id, 0) + 1
    return visit_id if ids[visit_id] == 1 else f"{visit_id}/{ids[visit_id]}"


def _result(score: str) -> str:
    if not score.isdigit():
        return NO_RESULT
    return next(result for lowest, result in BANDS if int(score) >= lowest)


def _scored(folder: Path) -> Iterator[Visit]:
    ids: dict[str, int] = {}
    for row in _distinct(saved_rows(folder, COUNTY_FILES)):
        place = slugged(text(row, "Name"), text(row, "Address"), text(row, "City"))
        day = us_day(row, "Inspected")
        yield Visit(
            id=_numbered(ids, f"{place}/{day}"),
            place_id=place,
            name=text(row, "Name"),
            address=text(row, "Address"),
            city=text(row, "City"),
            zip=text(row, "Zip").rstrip("-"),
            date=day,
            score=text(row, "Score"),
            result=_result(text(row, "Score")),
            link=SEARCH_URL,
        )


def _match_key(name: str, address: str, zip_code: str) -> tuple[str, str, str]:
    """What must agree for a closing to be a scored place's: name, street with its number, and zip."""
    street: list[str] = []
    for word in slugged(address).split("-"):
        if word in UNITS:
            break
        street.append(SHORT.get(word, word))
    return _name_key(name), " ".join(street), zip_code[:ZIP_DIGITS]


def _name_key(name: str) -> str:
    """The name's letters and digits, without what one list adds and the other leaves out."""
    plain = slugged(name.replace("'", "").replace("\u2019", "")).replace("mobile-food-unit", "mobile")
    return "".join(word for word in plain.split("-") if word not in LEFT_OUT_OF_NAMES)


def _closed(folder: Path, scored: list[Visit]) -> Iterator[Visit]:
    known: dict[tuple[str, str, str], dict[str, Visit]] = {}
    for visit in scored:
        known.setdefault(_match_key(visit.name, visit.address, visit.zip), {})[visit.place_id] = visit
    ids: dict[str, int] = {}
    for row in _distinct(saved_rows(folder, CLOSING_FILES)):
        if not row["Date"]:
            continue
        found = known.get(_match_key(text(row, "Name"), text(row, "Address"), text(row, "Zip")), {})
        yield _closing_visit(row, ids, list(found.values()))


def _closing_visit(row: Row, ids: dict[str, int], found: list[Visit]) -> Visit:
    """The closing at the one scored place it surely means, or at a place of its own."""
    name, address, city = text(row, "Name"), text(row, "Address"), text(row, "City")
    own = Visit(
        id="",
        place_id=slugged(name, address, city),
        name=name,
        address=address,
        city=city,
        zip=text(row, "Zip"),
        date=us_day(row, "Date"),
        kind="Closing",
        result=CLOSING,
        link=CLOSINGS_URL,
        findings=(Finding(text(row, "Purpose")),),
    )
    if len(found) == 1:
        [place] = found
        own = replace(
            own, place_id=place.place_id, name=place.name, address=place.address, city=place.city, zip=place.zip
        )
    return replace(own, id=_numbered(ids, f"{own.place_id}/closing/{own.date}"))


AGENCY = Agency(
    id="alabama",
    name="Alabama Department of Public Health",
    area="Alabama; scores leave out Jefferson and Mobile counties",
    state="AL",
    page_url=SEARCH_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    rolls_off=always,
    caution=(
        "The state gives only each place's latest score, with no violations or earlier inspections. Its list of "
        "closings covers 90 days; most places reopen within hours, so a listing doesn't mean a place is still closed."
    ),
)
