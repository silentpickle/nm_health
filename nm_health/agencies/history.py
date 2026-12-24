# Copyright (c) 2026 nm_health contributors
"""Inspections an agency's site no longer shows, carried from one download to the next.

Why: docs/DESIGN.md#many-agencies-one-database
"""

import json
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Saver, fetched_at, saved_json
from nm_health.agencies.record import Agency, Finding, Visit

ROLLED_OFF = "rolled-off.json"
GONE = "no longer listed by the agency"


def read(agency: Agency, folder: Path) -> list[Visit]:
    """Every inspection in the download, then those carried over from earlier ones, marked as no longer listed."""
    listed = list(agency.read(folder))
    ids = {visit.id for visit in listed}
    return listed + [_marked(visit) for visit in _carried(folder) if visit.id not in ids]


def carry_over(agency: Agency, saver: Saver, folder: Path, since: date) -> int:
    """Save into a new download what the last one had and the site has since stopped showing; returns how many."""
    if not fetched_at(folder):
        return 0
    listed = {visit.id for visit in agency.read(saver.folder)}
    before = {visit.id: visit for visit in (*_carried(folder), *agency.read(folder))}
    gone = [
        visit
        for number, visit in before.items()
        if number not in listed and visit.date >= since.isoformat() and agency.rolls_off(visit)
    ]
    if gone:
        saver.keep(json.dumps([asdict(visit) for visit in gone]).encode(), ROLLED_OFF, agency.page_url)
    return len(gone)


def _carried(folder: Path) -> list[Visit]:
    if not (folder / f"{ROLLED_OFF}.gz").exists():
        return []
    return [
        Visit(**{**row, "findings": tuple(Finding(**found) for found in row["findings"])})
        for row in saved_json(folder, ROLLED_OFF)
    ]


def _marked(visit: Visit) -> Visit:
    kind = f"{visit.kind}, {GONE}" if visit.kind else GONE.capitalize()
    return replace(visit, kind=kind)
