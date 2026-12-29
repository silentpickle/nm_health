# Copyright (c) 2026 nm_health contributors
"""Envision Connect's public pages: search for every place, then each one's permits, then each permit's inspections.

A search shows 50 places at most and doesn't say there were more, so a full one is split by zip, then by name.
"""

import hashlib
import json
import re
import string
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import ClassVar
from urllib.parse import urlencode

from nm_health.agencies import forms
from nm_health.agencies.collect import TRUST, Row, Saver, SourceError, saved_json, saved_rows, text
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.archive import download
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, NO_GRADE, Doors, Meaning, State, StatusTable, status_table
from nm_health.viewmodel import redact

PAUSE_SECONDS = 2.0
MOST_FOUND = 50  # a search that shows this many may have left some out
ZIP_DIGITS = 5
MOST_LETTERS = 100  # the longest name the search takes
# What a name may start with, and go on with; % _ and [ mean something else to the search.
FIRST_LETTERS = string.ascii_uppercase + string.digits + "!\"#$&'()*+,-./:;=?@"
NEXT_LETTERS = f" {FIRST_LETTERS}"
WILD = "%_"
SHORTEST_NAME = 3  # no place is known by one or two letters
LAST_RED = 27  # the county's page prints items 1 to 27 in red, as critical
STAMP = "%Y%m%dT%H%M%S"
NAME_CHARS = 16
CITY_LINE = re.compile(r"(.*?) ([A-Z]{2}) ?([\d-]*)")
STATE, INSPECTIONS = "state.json", "inspections"
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})
# Ventura's numbers for what it records among the violations. Why: docs/DESIGN.md#venturas-closures-are-violation-codes
SUSPENDED, OWNER_CLOSED, REINSTATED = "9998", "9990", "9994"
RECORDS = "999"  # numbers that start so are records about the permit or the visit
# Each number that decides a result, its word, and where it comes in a day; the first one a report has wins.
DECIDING = (
    (REINSTATED, "PERMIT REINSTATED", "2"),
    (SUSPENDED, "PERMIT SUSPENDED", "1"),
    (OWNER_CLOSED, "OWNER INITIATED CLOSURE", "1"),
)
# Repeated violations (kept as findings), and the four below that cite nothing.
REPEATED, NONE_SEEN, CORRECTED = "9996", "9995", "9997"
RELEASED = ("9991", "9992")  # impounded equipment, and impounded food
CITES_NOTHING = (*RELEASED, NONE_SEEN, CORRECTED)
KNOWN_RECORDS = (REINSTATED, SUSPENDED, OWNER_CLOSED, REPEATED, *CITES_NOTHING)
VENTURA_STATUSES = status_table(
    {
        NO_RESULT: NO_GRADE,
        "PERMIT SUSPENDED": CLOSED,
        "OWNER INITIATED CLOSURE": CLOSED,
        "PERMIT REINSTATED": Meaning(State.NO_GRADE, Doors.OPEN),  # what closed it is fixed; not a pass
    }
)
Ask = Callable[[str, str], list[Row]]  # the places for a start of a zip and some letters of a name
Split = Callable[[Ask, str, list[Row]], list[Row]]  # finds the rest of a zip whose answer is full


class Session(forms.Session[Page]):
    """Posts a question as JSON, as the site's own page does."""

    def _answer(self, url: str, form: forms.Form | None) -> Page:
        question = None if form is None else json.dumps(form).encode()
        return self.shown(url, download(url, self.user_agent, self.saver.timeout_seconds, TRUST, question))


@dataclass(frozen=True)
class Site:
    """One county's pages."""

    statuses: ClassVar[StatusTable] = STATUSES
    host: str
    page: str  # its food page's number
    route: str  # its food page's name in addresses people open
    food: str = "FOOD"  # what it calls a food permit's category
    homes: tuple[str, ...] = ()  # words in a permit's description that mean a private home
    anywhere: bool = False  # its name search finds the letters anywhere in a name, not only at the start
    describes: bool = False  # name a place's several unnamed permits by their descriptions

    @property
    def base(self) -> str:
        """The county's address."""
        return f"https://{self.host}"

    def url(self, call: str, **asked: str) -> str:
        """The address of one of the page's questions."""
        return f"{self.base}/api/pressAgentClient/{call}?{urlencode({'PressAgentOid': self.page, **asked})}"

    def place_url(self, facility: str, program: str) -> str:
        """The page a person opens for one permit."""
        return f"{self.base}/#/{self.route}/detail/{facility}/{program}"

    def fetch(self, saver: Saver, since: date) -> None:
        """Ask for every place, its food permits and their inspections; a stopped fetch goes on where it was."""
        saver.pause_seconds = max(saver.pause_seconds, PAUSE_SECONDS)
        session = Session(saver, saver.user_agent, Page)
        started = _started(saver, self.base)
        for place in self._places(session, started):
            self._save_place(session, place, started, since)
        saver.keep(json.dumps({"started": started}).encode(), STATE, self.base)

    def _places(self, session: Session, started: str) -> list[Row]:
        def ask(zip_start: str, name_start: str) -> list[Row]:
            question = {"Zip": zip_start} | ({"FacilityName": name_start} if name_start else {})
            asked = json.dumps(question)
            name = f"search-{started}-{hashlib.sha256(asked.encode()).hexdigest()[:NAME_CHARS]}.json"
            url = self.url("searchFacilities")
            return forms.once(session.saver, name, url, lambda: _search(session, url, question, anywhere=self.anywhere))

        split = _by_parts if self.anywhere else _by_start
        found = [row for digit in string.digits for row in _by_zip(ask, split, digit)]
        return list({row["Facility"]: row for row in found}.values())

    def _save_place(self, session: Session, place: Row, started: str, since: date) -> None:
        facility = place["Facility"]
        url = self.url("programs", FacilityId=facility)
        name = f"programs-{started}-{facility}.json"
        for program in forms.once(session.saver, name, url, lambda: _programs(session, url, self)):
            self._save_program(session, {**place, **program}, started, since)

    def _save_program(self, session: Session, row: Row, started: str, since: date) -> None:
        url = self.url("inspections", ProgramId=row["Program"])

        def ask() -> list[Row]:
            return [{**row, **found} for found in _inspections(session, url, since)]

        forms.once(session.saver, f"{INSPECTIONS}-{started}-{row['Program']}.json", url, ask)

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per saved inspection."""
        saved_json(folder, STATE)  # only a finished fetch has it
        for row in saved_rows(folder, INSPECTIONS):
            yield self._visit(row)

    def _visit(self, row: Row) -> Visit:
        street = " ".join(row["Address"].split())
        line = " ".join(row["CityStateZip"].split())
        town = CITY_LINE.fullmatch(line)
        permit = f" ({row['Identifier']})" if row["Identifier"] else ""
        return Visit(
            id=f"{row['Program']}-{row['Inspection']}",
            place_id=row["Program"],
            name=f"{' '.join(row['Name'].split())}{permit}",
            address=street,
            city=town[1].title() if town else line,
            zip=town[3] if town else "",
            date=row["Date"],
            kind=row["Kind"].capitalize(),
            result=NO_RESULT,
            link=self.place_url(row["Facility"], row["Program"]),
            findings=tuple(Finding(**finding) for finding in row["Findings"]),
        )


def _started(saver: Saver, source: str) -> str:
    """When this fetch began; a stopped one keeps its first time, even past midnight."""
    finished = (saved_json(f, STATE)["started"] for f in saver.earlier if (f / f"{STATE}.gz").exists())
    previous = next(finished, "nothing")

    def now() -> list[Row]:
        return [{"Started": today_utc().strftime(STAMP)}]

    return text(forms.once(saver, f"started-after-{previous}.json", source, now)[0], "Started")


# ---------- Searching ----------


def _by_zip(ask: Ask, split: Split, zip_start: str) -> list[Row]:
    """Every place in the zips that start so."""
    rows = ask(zip_start, "")
    if len(rows) < MOST_FOUND:
        return rows
    if len(zip_start) == ZIP_DIGITS:
        return rows + split(ask, zip_start, rows)
    return rows + [row for digit in string.digits for row in _by_zip(ask, split, zip_start + digit)]


def _by_parts(ask: Ask, zip_code: str, shown: list[Row]) -> list[Row]:
    """A full answer for one zip, where the search finds letters anywhere in a name.

    Every name with a letter whose answer wasn't full is found. Those left are made of full letters alone, so they hold
    a pair of them; then of full pairs alone, so they hold three letters made of two such pairs; and so on.
    """
    rows = list(shown)
    parts = list(NEXT_LETTERS)
    while parts:
        full: list[str] = []
        for part in parts:
            found = ask(zip_code, part)
            rows += found
            if len(found) >= MOST_FOUND:
                _say_hidden(zip_code, part, found)
                full.append(part)
        parts = [one + other[-1] for one in full for other in full if one[1:] == other[:-1]]
    return rows + [row for letter in _other_letters(rows) for row in ask(zip_code, letter)]


def _say_hidden(zip_code: str, part: str, found: list[Row]) -> None:
    """No longer part finds a place named just this one; answers go by name, so it's hidden if they end before it."""
    if len(part) >= SHORTEST_NAME and _name(found[-1]) <= part:
        sys.stderr.write(f"zip {zip_code}: a place named just {part!r} would be missing\n")


def _other_letters(rows: list[Row]) -> list[str]:
    """What names hold besides the usual letters, such as an accented one; the search reads % and _ as "anything"."""
    return sorted({letter for row in rows for letter in _name(row)} - {*NEXT_LETTERS, *WILD})


def _by_start(ask: Ask, zip_code: str, shown: list[Row]) -> list[Row]:
    return _by_name(ask, zip_code, "", shown)


def _by_name(ask: Ask, zip_code: str, start: str, shown: list[Row]) -> list[Row]:
    """A full answer for one zip, split by how the names go on. Stops when that can't find them all."""
    where = f"zip {zip_code}, names starting {start!r}"
    if sum(_name(row) == start for row in shown) >= MOST_FOUND or len(start) >= MOST_LETTERS:
        msg = f"{where}: {MOST_FOUND} or more, and no way left to split them"
        raise SourceError(msg)
    rows: list[Row] = []
    for letter in NEXT_LETTERS if start else FIRST_LETTERS:
        found = ask(zip_code, start + letter)
        full = len(found) >= MOST_FOUND
        rows += found + _by_name(ask, zip_code, start + letter, found) if full else found
    missed = {row["Facility"] for row in shown if _name(row) != start} - {row["Facility"] for row in rows}
    if missed:
        msg = f"{where}: {len(missed)} go on with a character we don't ask for"
        raise SourceError(msg)
    return rows


def _name(row: Row) -> str:
    return str(row["Name"]).upper()


# ---------- Asking ----------


def _list(session: Session, url: str, question: Row | None = None) -> list[Row]:
    """The list the site answers with, to a question posted as JSON or to the address alone."""
    page = session.ask(url, question, _expect_list)
    return list(json.loads(page.body))


def _expect_list(page: Page) -> None:
    if not page.body.lstrip().startswith(b"["):
        msg = f"{page.url}: not a list"
        raise WrongPageError(msg)


def _search(session: Session, url: str, question: Row, *, anywhere: bool) -> list[Row]:
    rows = _list(session, url, question)
    wanted = question.get("FacilityName", "")
    for row in rows:
        _expect_match(url, row, question["Zip"], wanted, anywhere=anywhere)
    fields = {"Facility": "FacilityId", "Name": "FacilityName", "Address": "Address", "CityStateZip": "CityStateZip"}
    return [{ours: row[theirs] or "" for ours, theirs in fields.items()} for row in rows]


def _expect_match(url: str, row: Row, zip_start: str, wanted: str, *, anywhere: bool) -> None:
    """A place that wasn't asked for would mean the question wasn't understood."""
    town = CITY_LINE.fullmatch(" ".join(row["CityStateZip"].split()))
    name = row["FacilityName"].upper()
    named = wanted in name if anywhere else name.startswith(wanted)
    if not (town and town[3].startswith(zip_start) and named):
        msg = f"{url}: asked for {wanted!r} in zip {zip_start} and was shown {row['FacilityName']!r}"
        raise WrongPageError(msg)


def _programs(session: Session, url: str, site: Site) -> list[Row]:
    """A place's food permits, less home kitchens."""
    permits = [
        row
        for row in _list(session, url)
        if row["ProgramCategory"] == site.food and not any(w in text(row, "FinDescription") for w in site.homes)
    ]
    several = site.describes and len(permits) > 1
    return [
        {
            "Program": row["ProgramId"],
            "Identifier": text(row, "ProgramIdentifier") or (text(row, "FinDescription") if several else ""),
        }
        for row in permits
    ]


def _inspections(session: Session, url: str, since: date) -> list[Row]:
    return [
        {
            "Inspection": row["Oid"],
            "Date": row["activity_date"][: len("2026-12-17")],
            "Kind": text(row, "service"),
            "Findings": [_finding(violation) for violation in row["violations"]],
        }
        for row in _list(session, url)
        if row["activity_date"] >= since.isoformat()
    ]


def _finding(row: Row) -> Row:
    """One violation, less any phone or email the inspector typed."""
    code = text(row, "violation_code")
    return {
        "text": text(row, "violation_description").removeprefix(f"{code} - "),
        "code": code,
        "note": redact(str(row["v_memo"] or "").strip()),
        "serious": code.isdigit() and int(code) <= LAST_RED,
    }


# ---------- Ventura County ----------


class VenturaSite(Site):
    """Ventura records suspensions and reopenings as numbered violations."""

    statuses: ClassVar[StatusTable] = VENTURA_STATUSES

    def _visit(self, row: Row) -> Visit:
        visit = super()._visit(row)
        result, order = _decided(visit.findings)
        cited = tuple(
            replace(f, serious=f.code in (SUSPENDED, OWNER_CLOSED))
            for f in visit.findings
            if f.code not in CITES_NOTHING
        )
        return replace(visit, result=result, order=order, findings=cited)


def _decided(findings: tuple[Finding, ...]) -> tuple[str, str]:
    """The result and its place in the day; a record we don't know gives its own words, which `load` leaves out."""
    for found in findings:
        if found.code.startswith(RECORDS) and found.code not in KNOWN_RECORDS:
            return f"{found.code} {found.text}", ""
    codes = {found.code for found in findings}
    return next(((word, order) for code, word, order in DECIDING if code in codes), (NO_RESULT, ""))


# ---------- The agencies ----------


def _agency(slug: str, covers: tuple[str, str], name: str, site: Site, caution: str) -> Agency:
    area, state = covers
    return Agency(
        id=slug,
        name=name,
        area=area,
        state=state,
        page_url=f"{site.base}/#/{site.route}/search",
        statuses=site.statuses,
        fetch=site.fetch,
        read=site.read,
        caution=caution,
    )


AGENCIES = (
    _agency(
        "snohomish-county",
        ("Snohomish County, Washington (Everett)", "WA"),
        "Snohomish County Health Department",
        Site("snohomishonline.envisionconnect.com", "0c75a5fa-3183-4b7c-b28e-a72200ed49a9", "pa1"),
        "Reports list violations with no overall result, and closures aren't marked. The county's violation "
        "points are left out.",
    ),
    _agency(
        "ventura-county",
        ("Ventura County, California", "CA"),
        "Ventura County Environmental Health Division",
        VenturaSite(
            "eco.vcrma.org",
            "fc6f4cff-629e-4caa-a7b9-aa7200df7bed",
            "pa1",
            food="FOOD PROGRAM",
            anywhere=True,
            describes=True,
            homes=("COTTAGE FOOD", "HOME KITCHEN", "MICROENTERPRISE", "MEHKO"),
        ),
        "No grade or score. A suspended permit or an owner's own closure is shown closed, though it may cover only "
        "part of a place, such as its bar; the inspector's note says. A follow-up that doesn't record the permit "
        "reinstated is shown with no result. Home kitchens are left out.",
    ),
)
