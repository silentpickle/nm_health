# Copyright (c) 2026 nm_health contributors
"""Closings that only an inspector's note tells of are listed for a person, and change no result."""

from dataclasses import replace
from pathlib import Path

import pytest

from nm_health.agencies import store, told_in_notes
from nm_health.agencies.record import Finding, Visit
from nm_health.agencies.registry import AGENCIES
from nm_health.statuses import CLOSED, GOOD, status_table

AGENCY = replace(AGENCIES["austin"], id="one", statuses=status_table({"Pass": GOOD, "Shut": CLOSED}))
ORDERED = "No hot water. Facility is ordered to close and cannot reopen."
FETCHED = "2026-12-20T00:00:00+00:00"


@pytest.mark.parametrize(
    ("note", "listed"),
    [
        (ORDERED, True),
        ("The operator VOLUNTARILY CLOSED the FSO.", True),
        ("The license has been suspended.", True),
        ("The store must close until approval is given.", True),
        ("A cease operation order was issued.", True),
        ("Facility must cease operations immediately.", True),
        ("Establishment is closed until hot water is restored.", True),
        ("Keep the lid closed. Doors must close tightly.", False),
        ("Suspended ceiling tiles are stained.", False),
        ("The unit was closed.", False),
    ],
)
def test_words_that_tell_of_a_closing(note: str, listed: bool) -> None:  # noqa: FBT001 - a table of cases
    """Orders, suspensions and voluntary closings are found; lids, doors and ceilings aren't."""
    assert bool(told_in_notes.TOLD.search(note)) is listed


def test_listed_once_and_not_when_shown_closed(tmp_path: Path) -> None:
    """An inspection is listed once however often its notes say it, and not at all when its result says closed."""
    base = Visit(id="old", place_id="7", name="Blue Cafe", address="1 Main St", date="2026-01-01", result="Pass")
    twice = (Finding("Water", note=ORDERED), Finding("Sink", note=ORDERED))
    visits = [
        replace(base, findings=twice),
        replace(base, id="shut", date="2026-02-01", result="Shut", findings=twice),
        replace(base, id="new", date="2026-03-01", findings=twice[:1]),
    ]
    conn = store.connect(tmp_path / "inspections.db")
    store.load(conn, AGENCY, visits, FETCHED)
    found = list(told_in_notes.told(conn))
    assert [(told.day, told.newest, told.result) for told in found] == [
        ("2026-03-01", True, "Pass"),
        ("2026-01-01", False, "Pass"),
    ]
    assert found[0].words == ORDERED
