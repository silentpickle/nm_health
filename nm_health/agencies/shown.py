# Copyright (c) 2026 nm_health contributors
"""An agency's rows as the site's own inspections, so the strip and the closure rules read any agency's words.

Why: docs/DESIGN.md#one-set-of-rules-for-every-agency
"""

from nm_health.agencies.queries import Rows
from nm_health.agencies.record import Agency
from nm_health.model import Inspection
from nm_health.signals import ClosedSpell
from nm_health.statuses import State, meaning
from nm_health.viewmodel import CELL_CLASSES, LEVEL_BY_STATE, LEVEL_NONE, NOTES_CODES, nice_date

STATE_LABEL = {
    State.GOOD: "Good standing",
    State.FIXES_OWED: "Open, fixes owed",
    State.FAILING: "Open, failing",
    State.CLOSED: "Closed",
    State.NO_GRADE: "No grade given",
}
SOONER = "Each closure is shown with the next result on file that lets the place open. It may have opened sooner."
NOTHING_LABEL = "No inspection on file"  # not "No inspection": some agencies show only their latest, or only closures


def inspections(about: Agency, rows: Rows) -> tuple[Inspection, ...]:
    """One place's inspections, newest first as the rows are, each with what this agency's word means."""
    return tuple(
        Inspection(
            inspection_id=row["id"],
            date=row["day"],
            kind=row["kind"],
            status=row["result"],
            name="",
            address="",
            permit_number=None,
            permit_type=None,
            report_file="",
            page=None,
            stated=meaning(about.statuses, row["result"]),
            rank=-row["position"],
        )
        for row in rows
    )


def legend(about: Agency) -> tuple[tuple[str, str], ...]:
    """The strip's shapes this agency's words can give, each with what it means."""
    states = {means.state for means in about.statuses.values()}
    keys = [
        (CELL_CLASSES[NOTES_CODES[LEVEL_BY_STATE[state]]], STATE_LABEL[state]) for state in State if state in states
    ]
    return (*keys, (LEVEL_NONE, NOTHING_LABEL))


def closure_text(spell: ClosedSpell) -> str:
    """When a place was closed and what opened it again; no length, since an agency may not list every visit."""
    closed = nice_date(spell.start)
    if spell.end is None:
        return f"Closed {closed}. No later result on file; it may be open again."
    if spell.days == 0:
        return f"Closed {closed}, and open again the same day: {spell.end_status}."
    return f"Closed {closed}. Open again by {nice_date(spell.end)}: {spell.end_status}."
