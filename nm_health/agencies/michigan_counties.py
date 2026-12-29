# Copyright (c) 2026 nm_health contributors
"""Detroit's suburbs: four Michigan counties that publish through Sword Solutions, asked a day at a time."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import combinations, count, starmap
from pathlib import Path
from urllib.parse import urlencode

from nm_health.agencies.collect import Row, Saver, SourceError, day, number, saved_json, saved_rows, slugged, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

SITE = "https://swordsolutions.com"
SERVICE = f"{SITE}/wp-admin/admin-ajax.php"  # its robots.txt allows this path
LISTED, DETAILS = "listed", "details"
PAGE = 20
READINGS = 5  # of one day's pages, before giving up on them
TRIALS = ("claudia-test-food-establishment", "claudia-test-food-establishment-2", "test")  # counties' own trial entries
US_DATE = "%m/%d/%Y"
PRIORITY = "P"
NO_RESULT = "No overall result given"
COMPLIANCE = {"True": "In compliance", "False": "Not in compliance", "": NO_RESULT}
STATUSES = status_table(
    {
        "In compliance": GOOD,
        "Not in compliance": Meaning(State.FIXES_OWED, Doors.UNKNOWN),
        NO_RESULT: NO_GRADE,
    }
)


def _days(first: date, last: date) -> Iterator[date]:
    return (first + timedelta(days=n) for n in range((last - first).days + 1))


def _asked(**query: str | int) -> str:
    return f"{SERVICE}?{urlencode(query)}"


def _listed(body: bytes) -> list[Row]:
    found = json.loads(body)
    if not isinstance(found, list):
        msg = f"Sword Solutions: not a list: {str(found)[:200]}"
        raise SourceError(msg)
    return found


def _details_name(inspection: str) -> str:
    return f"{DETAILS}-{inspection}.json"


@dataclass(frozen=True)
class County:
    """One county's number in the service."""

    number: int

    def fetch(self, saver: Saver, since: date) -> None:
        """Save the inspections since the date and each one's violations; violations already saved are reused."""
        for asked in _days(since, today_utc().date()):
            for inspection in sorted(self._day(saver, asked)):
                saver.once(_asked(action="get_details", header_id=inspection), _details_name(inspection))

    def _day(self, saver: Saver, asked: date) -> set[str]:
        """The day's inspections. Its pages can repeat a row and drop another, so they are read until none is owed."""
        found: set[str] = set()
        for reading in range(READINGS):
            rows = self._pages(saver, asked, reading)
            found.update(rows)
            if len(found) == len(rows):
                return found
        msg = f"Sword Solutions: county {self.number}'s pages for {asked} never agreed"
        raise SourceError(msg)

    def _pages(self, saver: Saver, asked: date, reading: int) -> list[str]:
        found: list[str] = []
        for page in count():
            url = _asked(
                action="get_locations",
                County=self.number,
                from_date=asked.strftime(US_DATE),
                to_date=asked.strftime(US_DATE),
                partial="on",
                page=page,
                type="sword",
            )
            rows = _listed(saver.get(url, f"{LISTED}-{asked}-{reading}-{page:04d}.json"))
            found += [text(row, "HeaderID") for row in rows]
            if len(rows) < PAGE:
                break
        return found


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection the county hasn't deleted, less its trial entries."""
    rows = {text(row, "HeaderID"): row for row in saved_rows(folder, LISTED)}.values()
    kept = [row for row in rows if text(row, "IsDeleted") == "0" and _known_as(row)[0] not in TRIALS]
    shared = _shared_licenses(kept)
    for row in kept:
        license_number = text(row, "License")
        place_id = "-".join(_known_as(row)) if license_number in shared else license_number
        yield _visit(row, place_id, saved_json(folder, _details_name(text(row, "HeaderID"))))


def _known_as(row: Row) -> tuple[str, str]:
    return slugged(text(row, "Name")), slugged(text(row, "Address"))


def _shared_licenses(rows: list[Row]) -> set[str]:
    """Blank, "PENDING", "555555": what a county types when a place has no license yet, so many places have it."""
    known: dict[str, set[tuple[str, str]]] = {}
    for row in rows:
        known.setdefault(text(row, "License"), set()).add(_known_as(row))
    return {"", *(number for number, places in known.items() if any(starmap(_unrelated, combinations(places, 2))))}


def _unrelated(one: tuple[str, str], other: tuple[str, str]) -> bool:
    """Neither the name nor the address agrees, so it isn't one place renamed or respelled."""
    return one[0] != other[0] and one[1] != other[1]


def _visit(row: Row, place_id: str, cited: list[Row]) -> Visit:
    inspection, compliance = text(row, "HeaderID"), text(row, "Compliance")
    return Visit(
        id=inspection,
        place_id=place_id,
        name=text(row, "Name"),
        address=f"{text(row, 'Address')} {text(row, 'Address2')}".strip(),
        city=text(row, "City").title(),
        zip=text(row, "ZipCode"),
        lat=number(row, "Latitude"),
        lng=number(row, "Longitude"),
        date=day(row, "IncidentDate"),
        order=inspection,
        kind=text(row, "IncidentType"),
        result=COMPLIANCE.get(compliance, compliance),
        link=_asked(action="get_details", header_id=inspection),
        findings=tuple(map(_finding, cited)),
    )


def _finding(row: Row) -> Finding:
    code = text(row, "Violation")
    words = text(row, "ViolationCategory").removeprefix(code).removeprefix(" - ")
    said = (text(row, column) for column in ("Locations", "Items", "Problems", "Corrections", "Comments"))
    return Finding(words, code, ". ".join(part.rstrip(".") for part in said if part), text(row, "PfcFlag") == PRIORITY)


LATE = "It can post an inspection weeks late."
NO_RESULTS = f"The county gives no overall result and doesn't mark closures. {LATE}"
NO_CLOSURES = f"The county says whether a place is in compliance, but doesn't mark closures. {LATE}"


def _agency(slug: str, name: str, area: str, county: int, caution: str = NO_RESULTS) -> Agency:
    return Agency(
        id=slug,
        name=name,
        area=area,
        state="MI",
        page_url=f"{SITE}/inspections/",
        statuses=STATUSES,
        undefined=("In compliance", "Not in compliance"),
        fetch=County(county).fetch,
        read=read,
        caution=caution,
    )


AGENCIES = (
    _agency("oakland-county", "Oakland County Health Division", "Oakland County, Michigan", 65),
    _agency("wayne-county", "Wayne County Public Health Division", "Wayne County outside Detroit, Michigan", 33),
    _agency("washtenaw-county", "Washtenaw County Health Department", "Ann Arbor and Washtenaw County, Michigan", 28),
    _agency("livingston-county", "Livingston County Health Department", "Livingston County, Michigan", 31, NO_CLOSURES),
)
