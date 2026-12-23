# Copyright (c) 2026 nm_health contributors
"""Detroit's suburbs: four Michigan counties that publish through Sword Solutions, asked a month at a time."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import count
from pathlib import Path
from urllib.parse import urlencode

from nm_health.agencies.collect import Row, Saver, SourceError, day, number, saved_json, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, status_table

SITE = "https://swordsolutions.com"
SERVICE = f"{SITE}/wp-admin/admin-ajax.php"  # its robots.txt allows this path
LISTED, DETAILS = "listed", "details"
PAGE = 20
PAST_ANY_MONTH = timedelta(days=32)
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


def _months(first: date, last: date) -> Iterator[tuple[date, date]]:
    """Each calendar month from the first day to the last, cut to those days."""
    while first <= last:
        following = (first.replace(day=1) + PAST_ANY_MONTH).replace(day=1)
        yield first, min(following - timedelta(days=1), last)
        first = following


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
        for first, last in _months(since, today_utc().date()):
            for inspection in self._month(saver, first, last):
                saver.once(_asked(action="get_details", header_id=inspection), _details_name(inspection))

    def _month(self, saver: Saver, first: date, last: date) -> list[str]:
        found: list[str] = []
        for page in count():
            url = _asked(
                action="get_locations",
                County=self.number,
                from_date=first.strftime(US_DATE),
                to_date=last.strftime(US_DATE),
                partial="on",
                page=page,
                type="sword",
            )
            rows = _listed(saver.get(url, f"{LISTED}-{first}-{page:04d}.json"))
            found += [text(row, "HeaderID") for row in rows]
            if len(rows) < PAGE:
                return found
        return found


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection the county hasn't deleted."""
    for row in {text(row, "HeaderID"): row for row in saved_rows(folder, LISTED)}.values():
        if text(row, "IsDeleted") == "0":
            yield _visit(row, saved_json(folder, _details_name(text(row, "HeaderID"))))


def _visit(row: Row, cited: list[Row]) -> Visit:
    inspection, compliance = text(row, "HeaderID"), text(row, "Compliance")
    return Visit(
        id=inspection,
        place_id=text(row, "License"),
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
        page_url=f"{SITE}/inspections/",
        statuses=STATUSES,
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
