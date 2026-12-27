# Copyright (c) 2026 nm_health contributors
"""Hedgehog, the public portal several health departments use: one list of places, then each place's inspections."""

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, number, saved_json, slugged, text
from nm_health.agencies.record import Finding, Visit

PLACES = "places.json"
INSPECTIONS, RESULTS = "inspections", "results"
FIELDS = ("facilityName", "siteAddress", "facilityType", "lastInspectionDate")
MET = ("In Compliance", "No Answer Selected", "Not Applicable", "Not Observed")  # answers that cite nothing
PRIORITY = "Priority"


@dataclass(frozen=True)
class Portal:
    """One department's portal: its address, its food program, and what to call an inspection with no rating."""

    site: str
    program: str
    unrated: str
    hidden: str = ""  # the word it prints in place of a rating it withholds

    @property
    def api(self) -> str:
        """Where the portal's own pages get their data."""
        return f"{self.site}/api/v0/portal/disclosure/program"

    def fetch(self, saver: Saver, since: date) -> None:
        """Save the list, and the inspections of places inspected since the date; what is already saved is reused."""
        question = {
            "sort": [{"field": "facilityName", "order": "asc"}],
            "disclosureProgramId": self.program,
            "fields": FIELDS,
        }
        listed = json.loads(saver.get(f"{self.api}/facilities", PLACES, question))["result"]
        for place in _recent(listed, "lastInspectionDate", since):
            url = f"{self.api}/{self.program}/facility/{place['id']}/inspectionDetails/"
            history = json.loads(saver.once(url, _saved_as(place)))
            for inspection in filter(_has_findings, _recent(history, "inspectionDate", since)):
                saver.once(f"{self.api}/inspectionResults/{inspection['id']}", f"{RESULTS}-{inspection['id']}.json")

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per inspection whose findings were saved, or that has none."""
        for place in saved_json(folder, PLACES)["result"]:
            if not (folder / f"{_saved_as(place)}.gz").exists():
                continue
            for inspection in saved_json(folder, _saved_as(place)):
                yield self._visit(place, inspection, _results(folder, inspection))

    def _visit(self, place: Row, inspection: Row, results: list[Row]) -> Visit:
        address, city, zip_code = _split_address(text(place, "siteAddress"))
        rating = text(inspection, "hazardRating")
        return Visit(
            id=text(inspection, "id"),
            place_id=text(place, "id"),
            name=text(place, "facilityName"),
            address=address,
            city=city,
            zip=zip_code,
            lat=number(place, "latitude"),
            lng=number(place, "longitude"),
            date=day(inspection, "inspectionDate"),
            order=text(inspection, "inspectionDate"),
            kind=text(inspection, "inspectionType"),
            result=self.unrated if rating in ("", self.hidden) else rating,
            link=f"{self.site}/#/{self.program}/disclosure/facility/{place['id']}/inspection/{inspection['id']}",
            findings=tuple(_findings(results)),
        )


def _split_address(whole: str) -> tuple[str, str, str]:
    """'204 Boise St, Middleton ID 83644' -> street, city, zip; a street alone stays whole."""
    street, _, where = whole.rpartition(", ")
    city_and_state, _, zip_code = where.rpartition(" ")
    if not street or not zip_code[:1].isdigit():
        return whole, "", ""
    return street, city_and_state.rpartition(" ")[0].title(), zip_code


def _recent(rows: Iterable[Row], column: str, since: date) -> Iterator[Row]:
    return (row for row in rows if day(row, column) >= since.isoformat())


def _saved_as(place: Row) -> str:
    """A place's inspections, under a name that changes when it is inspected again."""
    return f"{INSPECTIONS}-{place['id']}-{slugged(text(place, 'lastInspectionDate'))}.json"


def _has_findings(inspection: Row) -> bool:
    """False only when the portal says there are none."""
    counts = (inspection["criticalInfractionCount"], inspection["nonCriticalInfractionCount"])
    return inspection["hasInfractions"] is not False and counts != (0, 0)


def _results(folder: Path, inspection: Row) -> list[Row]:
    name = f"{RESULTS}-{inspection['id']}.json"
    results: list[Row] = saved_json(folder, name) if (folder / f"{name}.gz").exists() else []
    return results


def _findings(results: list[Row]) -> Iterator[Finding]:
    for item in results:
        if text(item, "result") in MET:
            continue
        for comment in item["cannedComments"] or [{}]:
            yield _finding(item, comment)


def _finding(item: Row, comment: Row) -> Finding:
    """The item cited; the rule it broke is spelled out only when the inspector wrote nothing."""
    code, _, rule = text(comment, "description").partition(" ")
    observed = text(comment, "observationComment") or text(item, "writtenComment")
    place = text(comment, "locationComment")
    corrected = "" if text(item, "result") == "Out of Compliance" else text(item, "result")
    words = text(item, "description")
    return Finding(
        text=words if observed or not rule else f"{words}: {rule}",
        code=code,
        note=". ".join(part.rstrip(".") for part in (place, observed, corrected) if part),
        serious=text(comment, "severity") == PRIORITY,
    )
