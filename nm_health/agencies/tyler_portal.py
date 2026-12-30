# Copyright (c) 2026 nm_health contributors
"""Sites with one app: every place, newest inspection first, five at a time; then each place's own inspections."""

import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import count
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import NO_GRADE, status_table
from nm_health.viewmodel import redact

PLACES, INSPECTIONS = "places", "inspections"
LAST_INSPECTED, INSPECTED, PURPOSE = "Last Inspection Date", "Inspection Date", "Inspection Purpose"
US_DASHES = "%m-%d-%Y"
PAUSE_SECONDS = 2  # the server answers 503 when asked faster
NUMBER_KEYS = ("inspID", "inspectionID", "mpirID")  # restaurants; shellfish and dairies; milk plants
REPORT_KEYS = (*NUMBER_KEYS, "domainID", "rtype", "dsn", "public")  # what a report's address needs
NOTE_LABEL = "Comments:"  # before the inspector's words on one violation
ACCOMPANIED = re.compile(r"[^.\n]*\baccompanied by\b.*", re.IGNORECASE)  # names the staff who came
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})


def _json_rows(body: bytes, area: str) -> list[Row]:
    found = json.loads(body)
    if not isinstance(found, list):
        msg = f"{area}: not a list: {str(found)[:200]}"
        raise SourceError(msg)
    return found


def _labelled(row: Row) -> Row:
    """{"1": "Inspection Date: 12-21-2026"} -> {"Inspection Date": "12-21-2026"}."""
    parts = (str(cell).partition(":") for cell in row["columns"].values())
    return {label: value.strip() for label, colon, value in parts if colon}


def _day(labelled: Row, label: str) -> str:
    value = text(labelled, label)
    return datetime.strptime(value, US_DASHES).date().isoformat() if value else ""  # noqa: DTZ007 - a day, no time


def _split_address(whole: str) -> tuple[str, str, str]:
    """'350 FAIR STREET WARWICK RI 02888' -> all but the state, and the zip; some food trucks are from other states.

    Nothing separates the street from the town, so no city is given.
    """
    line = " ".join(whole.split())
    rest, _, zip_code = line.rpartition(" ")
    address, _, state = rest.rpartition(" ")
    if not zip_code[:1].isdigit():
        return line, "", ""
    return (address if state == "RI" else rest), "", zip_code


def _split_lines(whole: str) -> tuple[str, str, str]:
    """Street on the first line, "AMBLER, PA 19002" on the second; another state stays with its town."""
    street, _, last = whole.partition("\n")
    town, comma, rest = last.strip().rpartition(",")
    if not comma:
        return " ".join(whole.split()), "", ""
    state, _, zip_code = rest.strip().partition(" ")
    city = town if state == "PA" else f"{town}, {state}"
    return " ".join(street.split()), " ".join(city.split()), zip_code.strip()


def _finding(cited: str) -> Finding:
    code, _, words = cited.partition(" - ")
    return Finding(words.strip().capitalize(), code)


def _each_cited(violations: Row) -> Iterator[Finding]:
    """Every entry is a rule."""
    return (_finding(cited) for items in violations.values() for cited in items)


def _noted(items: list[str]) -> Finding:
    """One violation: the rule, then what the inspector wrote about it."""
    cited, *notes = items
    if cited.startswith(NOTE_LABEL) or not all(note.startswith(NOTE_LABEL) for note in notes):
        msg = f"a violation is not a rule and its comments: {str(items)[:200]}"
        raise SourceError(msg)
    note = " ".join(" ".join(note.removeprefix(NOTE_LABEL).split()) for note in notes)
    return replace(_finding(cited), note=note)


def _each_noted(violations: Row) -> Iterator[Finding]:
    return map(_noted, violations.values())


def _clean(item: str) -> str:
    """The inspector's words without emails, phones or the names of who came along."""
    return redact(ACCOMPANIED.sub("", item)).strip()


def _expect_place(page: Page, area: str, place: str) -> None:
    others = {str(row["facilityId"]) for row in _json_rows(page.body, area)} - {place}
    if others:
        msg = f"{page.url}: asked for place {place} and was shown {sorted(others)}"
        raise WrongPageError(msg)


@dataclass(frozen=True)
class Portal:
    """One place's copy of the app."""

    area: str  # for people, and in error messages
    state: str
    site: str
    folder: str  # the app's folder on the site
    list_end: str  # what follows the page number in the list's address
    report_keys: tuple[str, ...]  # what a report's address needs
    split_address: Callable[[str], tuple[str, str, str]]  # street, town and zip from the list's address
    findings: Callable[[Row], Iterator[Finding]] = _each_cited  # from an inspection's "violations"
    private: bool = False  # its inspections name people, so only what is read is saved

    @property
    def api(self) -> str:
        """Where the app's data comes from."""
        return f"{self.site}/{self.folder}/API/index.cfm"

    def fetch(self, saver: Saver, since: date) -> None:
        """Save the list back to the date, then each listed place's inspections, unless saved since its last one."""
        saver = replace(saver, pause_seconds=max(saver.pause_seconds, PAUSE_SECONDS))
        listed: dict[str, str] = {}
        for page in count():
            body = saver.attempt(f"{self.api}/facilities/{page}{self.list_end}", f"{PLACES}-{page:05d}.json")
            if body is None:  # one bad record breaks its page
                continue
            places = _json_rows(body, self.area)
            days = {str(place["id"]): _day(_labelled(place), LAST_INSPECTED) for place in places}
            recent = {place: day for place, day in days.items() if day >= since.isoformat()}
            listed = {**recent, **listed}
            if len(recent) < len(places) or not places:
                break
        session = forms.Session(saver, saver.user_agent, Page)
        for place, day in listed.items():
            self._save_inspections(session, place, f"{INSPECTIONS}-{place}-{day}.json")

    def _save_inspections(self, session: forms.Session[Page], place: str, name: str) -> None:
        url = f"{self.api}/inspectionsData/{quote(place)}"
        if not self.private:
            session.saver.once(url, name)
            return

        def ask() -> list[Row]:
            page = session.ask(url, check=lambda shown: _expect_place(shown, self.area, place))
            return [self._extracted(row) for row in _json_rows(page.body, self.area)]

        forms.once(session.saver, name, url, ask)

    def _extracted(self, row: Row) -> Row:
        """What is read of an inspection: no overall comments, which name people, and no sign-in details."""
        kept = {key: value for key, value in _labelled(row).items() if key in (INSPECTED, PURPOSE)}
        return {
            "inspectionId": row["inspectionId"],
            "facilityId": row["facilityId"],
            "printablePath": self._stripped(row["printablePath"]),
            "columns": {str(number): f"{key}: {value}" for number, (key, value) in enumerate(kept.items())},
            "violations": {key: [_clean(item) for item in items] for key, items in row["violations"].items()},
        }

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per inspection of each listed place; a place with none answers one row numbered 0."""
        places = {text(row, "id"): row for row in saved_rows(folder, PLACES)}
        for row in saved_rows(folder, INSPECTIONS):
            if row["inspectionId"]:
                yield self._visit(row, places[text(row, "facilityId")])

    def _stripped(self, printable: str) -> str:
        """The report's path, less the sign-in details the source puts in it."""
        report = urlsplit(printable)
        asked = parse_qs(report.query)
        kept = {key: asked[key][0] for key in self.report_keys if key in asked}
        return report._replace(query=urlencode(kept)).geturl()

    def _link(self, printable: str) -> str:
        return urljoin(f"{self.site}/{self.folder}/", self._stripped(printable))

    def _visit(self, row: Row, place: Row) -> Visit:
        about = _labelled(row)
        address, city, zip_code = self.split_address(str(place.get("mapAddress") or ""))
        return Visit(
            id=text(row, "inspectionId"),
            place_id=text(row, "facilityId"),
            name=text(place, "name"),
            address=address,
            city=city,
            zip=zip_code,
            date=_day(about, INSPECTED),
            order=text(row, "inspectionId"),
            kind=text(about, PURPOSE),
            result=NO_RESULT,
            link=self._link(row["printablePath"]),
            findings=tuple(dict.fromkeys(self.findings(row["violations"]))),
        )


def _agency(slug: str, name: str, portal: Portal, page_url: str, caution: str) -> Agency:
    return Agency(
        id=slug,
        name=name,
        area=portal.area,
        state=portal.state,
        page_url=page_url,
        statuses=STATUSES,
        fetch=portal.fetch,
        read=portal.read,
        caution=caution,
    )


RHODE_ISLAND = Portal(
    "Rhode Island",
    "RI",
    "https://ri.healthinspections.us",
    "ri",
    "/0",
    REPORT_KEYS,
    _split_address,
)
MONTGOMERY = Portal(
    "Montgomery County, Pennsylvania",
    "PA",
    "https://pa.healthinspections.us",
    "montgomery",
    "",
    ("inspectionID", "parentTableName", "dsn", "domainid", "public"),
    _split_lines,
    _each_noted,
    private=True,
)

AGENCIES = (
    _agency(
        "rhode-island",
        "Rhode Island Department of Health",
        RHODE_ISLAND,
        f"{RHODE_ISLAND.site}/",
        "The state publishes the violations found, with no overall result and no closures.",
    ),
    _agency(
        "montgomery-county-pa",
        "Montgomery County Office of Public Health",
        MONTGOMERY,
        f"{MONTGOMERY.site}/{MONTGOMERY.folder}/",
        "The county publishes the violations found, with no overall result. It doesn't mark closures: an order to "
        "close is only in the inspector's overall comments, which aren't shown here.",
    ),
)
