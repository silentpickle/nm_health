# Copyright (c) 2026 nm_health contributors
"""Inspections whose notes tell of a closing that the agency's result doesn't, for a person to read.

The words alone don't settle it: an agency may paste "must remain closed" under a problem fixed on the spot. So nothing
here changes a result (docs/DESIGN.md#many-agencies-one-database).
"""

import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass

from nm_health.statuses import State

AROUND = 100  # letters shown on each side of the words found
_PERMIT = r"(?:permit|license|licence) (?:is |was |has been |hereby |immediately )*suspended"
_PLACE = r"(?:facility|establishment|restaurant|business|unit|fso)"
TOLD = re.compile(
    rf"ordered (?:to be |to )?(?:remain )?clos|order(?:ed)? to close\b|voluntar\w+ clos|{_PERMIT}|cease (?:all )?(?:food )?operations?\b|must close until"
    rf"|{_PLACE} (?:is |was |has been |must |shall |to |hereby )*(?:be |remain )?closed (?:until|due|by the)",
    re.IGNORECASE,
)
QUERY = """
SELECT i.agency, i.id, i.day, i.result, i.link, i.position, p.name, f.note
FROM findings f
JOIN inspections i ON i.agency = f.agency AND i.id = f.inspection_id
JOIN places p ON p.agency = i.agency AND p.id = i.place_id
WHERE i.state <> ? AND (f.note LIKE '%clos%' OR f.note LIKE '%suspen%' OR f.note LIKE '%cease%')
ORDER BY i.agency, i.day DESC, i.id, f.position
"""


@dataclass(frozen=True)
class Told:
    """One inspection to read, with the words that brought it here."""

    agency: str
    day: str
    name: str
    result: str
    newest: bool  # the place's latest inspection, so the closing may still stand
    words: str
    link: str


def told(conn: sqlite3.Connection) -> Iterator[Told]:
    """Each such inspection once, by agency, newest first."""
    seen: set[tuple[str, str]] = set()
    for row in conn.execute(QUERY, (State.CLOSED.value,)):
        found = TOLD.search(row["note"])
        key = (row["agency"], row["id"])
        if not found or key in seen:
            continue
        seen.add(key)
        words = row["note"][max(0, found.start() - AROUND) : found.end() + AROUND]
        yield Told(row["agency"], row["day"], row["name"], row["result"], row["position"] == 0, words, row["link"])
