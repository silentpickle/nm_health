# Copyright (c) 2026 nm_health contributors
"""Sites with one app: every place, newest inspection first, five at a time; then each place's own inspections."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from datetime import date, datetime
from itertools import count
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit

from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import NO_GRADE, status_table

PLACES, INSPECTIONS = "places", "inspections"
LAST_INSPECTED, INSPECTED, PURPOSE = "Last Inspection Date", "Inspection Date", "Inspection Purpose"
US_DASHES = "%m-%d-%Y"
PAUSE_SECONDS = 2  # the server answers 503 when asked faster
NUMBER_KEYS = ("inspID", "inspectionID", "mpirID")  # restaurants; shellfish and dairies; milk plants
REPORT_KEYS = (*NUMBER_KEYS, "domainID", "rtype", "dsn", "public")  # what a report's address needs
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


def _split_address(whole: str) -> tuple[str, str]:
    """'350 FAIR STREET WARWICK RI 02888' -> all but the state, and the zip; some food trucks are from other states."""
    rest, _, zip_code = whole.rpartition(" ")
    address, _, state = rest.rpartition(" ")
    if not zip_code[:1].isdigit():
        return whole, ""
    return (address, zip_code) if state == "RI" else (rest, zip_code)


def _finding(cited: str) -> Finding:
    code, _, words = cited.partition(" - ")
    return Finding(words.strip().capitalize(), code)


@dataclass(frozen=True)
class Portal:
    """One place's copy of the app."""

    area: str  # for people, and in error messages
    site: str
    folder: str  # the app's folder on the site
    list_end: str  # what follows the page number in the list's address
    report_keys: tuple[str, ...]  # what a report's address needs
    split_address: Callable[[str], tuple[str, str]]  # street and zip from the list's address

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
        for place, day in listed.items():
            saver.once(f"{self.api}/inspectionsData/{quote(place)}", f"{INSPECTIONS}-{place}-{day}.json")

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per inspection of each listed place; a place with none answers one row numbered 0."""
        places = {text(row, "id"): row for row in saved_rows(folder, PLACES)}
        for row in saved_rows(folder, INSPECTIONS):
            if row["inspectionId"]:
                yield self._visit(row, places[text(row, "facilityId")])

    def _link(self, printable: str) -> str:
        """The report's address, less the sign-in details the source puts in it."""
        report = urlsplit(urljoin(f"{self.site}/{self.folder}/", printable))
        asked = parse_qs(report.query)
        kept = {key: asked[key][0] for key in self.report_keys if key in asked}
        return report._replace(query=urlencode(kept)).geturl()

    def _visit(self, row: Row, place: Row) -> Visit:
        about = _labelled(row)
        address, zip_code = self.split_address(text(place, "mapAddress"))
        cited = (item for items in row["violations"].values() for item in items)
        return Visit(
            id=text(row, "inspectionId"),
            place_id=text(row, "facilityId"),
            name=text(place, "name"),
            address=address,
            zip=zip_code,
            date=_day(about, INSPECTED),
            order=text(row, "inspectionId"),
            kind=text(about, PURPOSE),
            result=NO_RESULT,
            link=self._link(row["printablePath"]),
            findings=tuple(dict.fromkeys(map(_finding, cited))),
        )


def _agency(slug: str, name: str, portal: Portal, caution: str) -> Agency:
    return Agency(
        id=slug,
        name=name,
        area=portal.area,
        page_url=f"{portal.site}/",
        statuses=STATUSES,
        fetch=portal.fetch,
        read=portal.read,
        caution=caution,
    )


RHODE_ISLAND = Portal(
    "Rhode Island",
    "https://ri.healthinspections.us",
    "ri",
    "/0",
    REPORT_KEYS,
    _split_address,
)

AGENCIES = (
    _agency(
        "rhode-island",
        "Rhode Island Department of Health",
        RHODE_ISLAND,
        "The state publishes the violations found, with no overall result and no closures.",
    ),
)
