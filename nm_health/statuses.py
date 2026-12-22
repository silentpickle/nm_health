# Copyright (c) 2026 nm_health contributors
"""What each agency's status words mean: one table per agency, its own words to a shared state.

Why: docs/DESIGN.md#each-agencys-words-map-to-shared-states
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum


class State(StrEnum):
    """Where an inspection leaves a place, the same for every agency (docs/status-flows.md)."""

    GOOD = "good standing"
    FIXES_OWED = "open, fixes owed"
    FAILING = "open, failing"
    CLOSED = "closed for health"
    NO_GRADE = "no grade"


class Doors(StrEnum):
    """Whether the result lets the place operate; UNKNOWN when the agency's word doesn't say."""

    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Meaning:
    """What one status word says."""

    state: State
    doors: Doors


StatusTable = Mapping[str, Meaning]

GOOD = Meaning(State.GOOD, Doors.OPEN)
FIXES_OWED = Meaning(State.FIXES_OWED, Doors.OPEN)
FAILING = Meaning(State.FAILING, Doors.OPEN)
CLOSED = Meaning(State.CLOSED, Doors.CLOSED)
NO_GRADE = Meaning(State.NO_GRADE, Doors.UNKNOWN)


def _key(word: str) -> str:
    """Case and spacing vary between an agency's own reports; nothing else may."""
    return " ".join(word.casefold().split())


def status_table(words: StatusTable) -> StatusTable:
    """An agency's words, ready for `meaning`."""
    return {_key(word): meaning for word, meaning in words.items()}


# City of Albuquerque Environmental Health Department: every status in its weekly reports and status feed since 2020.
ALBUQUERQUE = status_table(
    {
        "Approved": GOOD,
        "Approved - Upgrade": GOOD,
        "Conditional Approved": FIXES_OWED,
        "Unsatisfactory Re-Inspection Required": FAILING,
        "Unsatisfactory - Not In Compliance": FAILING,
        "Closure Re-Inspection Required": CLOSED,
        "Immediate Closure": CLOSED,
        "Immediate Closure - Imminent Health Hazard": CLOSED,
        "Unsatisfactory - Immediate Closure": CLOSED,
        "Non-Graded": NO_GRADE,
    }
)


def meaning(table: StatusTable, status: str) -> Meaning:
    """What the word says; a word the table doesn't list says nothing (`unlisted` keeps those out of the record)."""
    return table.get(_key(status), NO_GRADE)


def unlisted(table: StatusTable, statuses: Iterable[str]) -> list[str]:
    """The words the table doesn't list, once each, in order."""
    return [status for status in dict.fromkeys(statuses) if _key(status) not in table]
