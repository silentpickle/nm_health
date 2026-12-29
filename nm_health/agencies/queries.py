# Copyright (c) 2026 nm_health contributors
"""What the pages ask the shared database. Plain SQL that Postgres also runs, so hosting can change later."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from nm_health.agencies.subjects import Subject
from nm_health.statuses import State

PAGE_SIZE = 50
MOST_UNSORTED = 20
RECENT_CLOSURES = 20
Rows = list[sqlite3.Row]


@dataclass(frozen=True)
class PlaceRecord:
    """One place, its inspections newest first, and what each found."""

    place: sqlite3.Row
    inspections: Rows
    findings: dict[str, Rows]


def open_read_only(path: Path) -> sqlite3.Connection:
    """The database for reading; a missing one is an error, not a new empty file."""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def agencies(conn: sqlite3.Connection) -> Rows:
    """Every loaded agency, by the area it covers."""
    return conn.execute("SELECT * FROM agencies ORDER BY area").fetchall()


def agency(conn: sqlite3.Connection, agency_id: str) -> sqlite3.Row | None:
    """One agency, or None."""
    row: sqlite3.Row | None = conn.execute("SELECT * FROM agencies WHERE id = ?", (agency_id,)).fetchone()
    return row


def result_counts(conn: sqlite3.Connection, agency_id: str) -> Rows:
    """How often the agency gave each result, most often first."""
    return conn.execute(
        "SELECT result, state, COUNT(*) AS count FROM inspections WHERE agency = ? "
        "GROUP BY result, state ORDER BY count DESC",
        (agency_id,),
    ).fetchall()


def subject_counts(conn: sqlite3.Connection, agency_id: str) -> Rows:
    """How many places were cited under a rule about each subject, most first."""
    return conn.execute(
        "SELECT s.subject, COUNT(DISTINCT i.place_id) AS places "
        "FROM findings f JOIN subjects s ON s.agency = f.agency AND s.code = f.code AND s.text = f.text "
        "JOIN inspections i ON i.agency = f.agency AND i.id = f.inspection_id "
        "WHERE f.agency = ? AND s.subject <> ? GROUP BY s.subject ORDER BY places DESC, s.subject",
        (agency_id, Subject.NOT_STATED.value),
    ).fetchall()


def unsorted_citations(conn: sqlite3.Connection) -> Rows:
    """The commonest rules cited that have no subject yet, with how often; for improving the subject rules."""
    return conn.execute(
        "SELECT f.agency, f.code, f.text, COUNT(*) AS count FROM findings f "
        "LEFT JOIN subjects s ON s.agency = f.agency AND s.code = f.code AND s.text = f.text "
        "WHERE s.subject IS NULL GROUP BY f.agency, f.code, f.text ORDER BY count DESC, f.agency, f.text LIMIT ?",
        (MOST_UNSORTED,),
    ).fetchall()


def recent_closures(conn: sqlite3.Connection, agency_id: str) -> Rows:
    """The newest closures, each with the result that came after it, if one is on file."""
    return conn.execute(
        "SELECT i.day, i.result, p.name, p.address, p.city, p.slug, i.id, "
        "later.day AS later_day, later.result AS later_result, later.state AS later_state "
        "FROM inspections i JOIN places p ON p.agency = i.agency AND p.id = i.place_id "
        "LEFT JOIN inspections later ON later.agency = i.agency AND later.place_id = i.place_id "
        "AND later.position = i.position - 1 "
        "WHERE i.agency = ? AND i.state = ? ORDER BY i.day DESC, p.name LIMIT ?",
        (agency_id, State.CLOSED.value, RECENT_CLOSURES),
    ).fetchall()


def _like(word: str) -> str:
    """The word anywhere in the text; % and _ are ordinary characters in a search."""
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


CITED_ABOUT = (
    "p.id IN (SELECT i.place_id FROM findings f "
    "JOIN subjects s ON s.agency = f.agency AND s.code = f.code AND s.text = f.text "
    "JOIN inspections i ON i.agency = f.agency AND i.id = f.inspection_id WHERE f.agency = ? AND s.subject = ?)"
)


def find_places(conn: sqlite3.Connection, text: str, agency_id: str, page: int, subject: str = "") -> Rows:
    """Places whose name, address, city or zip hold every word, newest inspection first; one extra row means more.

    With a subject, only the agency's places cited under a rule about it.
    """
    words = text.lower().split()
    where = ["p.search LIKE ? ESCAPE '\\'"] * len(words) + ["p.agency = ?"] * bool(agency_id)
    where += [CITED_ABOUT] * bool(subject)
    values = [_like(word) for word in words] + [agency_id] * bool(agency_id)
    values += [agency_id, subject] * bool(subject)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    order = "ORDER BY p.latest_day DESC, p.name, p.slug"
    chosen = f"SELECT * FROM places p {clause} {order} LIMIT ? OFFSET ?"  # noqa: S608 - only our own text
    sql = (  # the page's places first, then what belongs to them: joining every place first is slow
        f"SELECT p.*, i.state, a.area FROM ({chosen}) p JOIN agencies a ON a.id = p.agency "  # noqa: S608
        f"JOIN inspections i ON i.agency = p.agency AND i.place_id = p.id AND i.position = 0 {order}"
    )
    return conn.execute(sql, [*values, PAGE_SIZE + 1, page * PAGE_SIZE]).fetchall()


def histories(conn: sqlite3.Connection, places: Rows) -> dict[tuple[str, str], Rows]:
    """The inspections of the listed places, newest first, by agency and place."""
    found: dict[tuple[str, str], Rows] = {(place["agency"], place["id"]): [] for place in places}
    if not found:
        return found
    marks = ", ".join(["(?, ?)"] * len(found))
    sql = (
        "SELECT agency, place_id, id, position, day, kind, result FROM inspections "  # noqa: S608 - only marks
        f"WHERE (agency, place_id) IN (VALUES {marks}) ORDER BY position"
    )
    for row in conn.execute(sql, [value for key in found for value in key]):
        found[row["agency"], row["place_id"]].append(row)
    return found


def place_record(conn: sqlite3.Connection, agency_id: str, slug: str) -> PlaceRecord | None:
    """Everything on file for one place, or None."""
    place = conn.execute("SELECT * FROM places WHERE agency = ? AND slug = ?", (agency_id, slug)).fetchone()
    if place is None:
        return None
    keys = (agency_id, place["id"])
    inspections = conn.execute(
        "SELECT * FROM inspections WHERE agency = ? AND place_id = ? ORDER BY position", keys
    ).fetchall()
    found = conn.execute(
        "SELECT f.*, s.subject FROM findings f JOIN inspections i ON i.agency = f.agency AND i.id = f.inspection_id "
        "LEFT JOIN subjects s ON s.agency = f.agency AND s.code = f.code AND s.text = f.text "
        "WHERE i.agency = ? AND i.place_id = ? ORDER BY f.position",
        keys,
    ).fetchall()
    findings: dict[str, Rows] = {}
    for row in found:
        findings.setdefault(row["inspection_id"], []).append(row)
    return PlaceRecord(place, inspections, findings)
