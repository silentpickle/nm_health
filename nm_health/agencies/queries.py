# Copyright (c) 2026 nm_health contributors
"""What the pages ask the shared database. Plain SQL that Postgres also runs, so hosting can change later."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from nm_health.agencies.subjects import Subject
from nm_health.agencies.towns import searchable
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
        "GROUP BY result, state ORDER BY count DESC, result",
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
        "WHERE i.agency = ? AND i.state = ? ORDER BY i.day DESC, p.name, i.position, i.id LIMIT ?",
        (agency_id, State.CLOSED.value, RECENT_CLOSURES),
    ).fetchall()


@dataclass(frozen=True)
class Wanted:
    """Which places to list. Every part given must hold, except that `near` only puts its own first."""

    text: str = ""  # words that the name, address, town or zip hold, all of them
    agency: str = ""
    subject: str = ""  # cited under a rule about it
    state: str = ""  # its postal code
    town: str = ""  # its key (towns.key)
    near: str = ""  # a town's key that the text seems to name
    rest: str = ""  # the text without that town


def _like(word: str) -> str:
    """The word anywhere in the text; % and _ are ordinary characters in a search."""
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


CITED_ABOUT = (
    "p.id IN (SELECT i.place_id FROM findings f "
    "JOIN subjects s ON s.agency = f.agency AND s.code = f.code AND s.text = f.text "
    "JOIN inspections i ON i.agency = f.agency AND i.id = f.inspection_id WHERE f.agency = ? AND s.subject = ?)"
)
Clause = tuple[str, list[object]]


def _holding(text: str) -> Clause:
    """All the words somewhere in the place's search text."""
    words = searchable(text).split()
    return " AND ".join(["p.search LIKE ? ESCAPE '\\'"] * len(words)) or "TRUE", [_like(word) for word in words]


def _named(wanted: Wanted) -> Clause:
    """The words anywhere, or the town they name and the rest: "St. Louis" is also written "Saint Louis"."""
    anywhere, words = _holding(wanted.text)
    if not wanted.near:
        return anywhere, words
    beside, rest = _holding(wanted.rest)
    return f"(({anywhere}) OR (p.town = ? AND {beside}))", [*words, wanted.near, *rest]


def _clauses(wanted: Wanted) -> list[Clause]:
    """What each part of the question asks of a place."""
    asked: list[tuple[str, Clause]] = [
        (wanted.text, _named(wanted)),
        (wanted.agency, ("p.agency = ?", [wanted.agency])),
        (wanted.subject, (CITED_ABOUT, [wanted.agency, wanted.subject])),
        (wanted.state, ("p.state_code = ?", [wanted.state])),
        (wanted.town, ("p.town = ?", [wanted.town])),
    ]
    return [clause for part, clause in asked if part]


def find_places(conn: sqlite3.Connection, wanted: Wanted, page: int) -> Rows:
    """The places wanted, newest inspection first; one extra row means more."""
    clauses = _clauses(wanted)
    where = f"WHERE {' AND '.join(sql for sql, _ in clauses)}" if clauses else ""
    values = [wanted.near, *(value for _, asked in clauses for value in asked)]
    order = "ORDER BY p.near DESC, p.latest_day DESC, p.name, p.slug"
    chosen = f"SELECT p.*, p.town = ? AS near FROM places p {where} {order.replace('p.near', 'near')} LIMIT ? OFFSET ?"  # noqa: S608 - only our own text
    sql = (  # the page's places first, then what belongs to them: joining every place first is slow
        f"SELECT p.*, i.state, a.area FROM ({chosen}) p JOIN agencies a ON a.id = p.agency "  # noqa: S608
        f"JOIN inspections i ON i.agency = p.agency AND i.place_id = p.id AND i.position = 0 {order}"
    )
    return conn.execute(sql, [*values, PAGE_SIZE + 1, page * PAGE_SIZE]).fetchall()


def towns_called(conn: sqlite3.Connection, town: str) -> Rows:
    """Each state with a town of this name (its key), and how many places we have there, most first."""
    return conn.execute(
        "SELECT state_code, town, MAX(city) AS city, COUNT(*) AS places FROM places WHERE town = ? "
        "GROUP BY state_code, town ORDER BY places DESC, state_code",
        (town,),
    ).fetchall()


def towns_in(conn: sqlite3.Connection, state: str) -> Rows:
    """Every town of a state with how many places we have there, most first."""
    return conn.execute(
        "SELECT town, MAX(city) AS city, COUNT(*) AS places FROM places WHERE state_code = ? AND town <> '' "
        "GROUP BY town ORDER BY places DESC, town",
        (state,),
    ).fetchall()


def agencies_in_town(conn: sqlite3.Connection, state: str, town: str) -> Rows:
    """Who inspects the town's places, and how many each."""
    return conn.execute(
        "SELECT a.id, a.area, a.name, COUNT(*) AS places FROM places p JOIN agencies a ON a.id = p.agency "
        "WHERE p.state_code = ? AND p.town = ? GROUP BY a.id, a.area, a.name ORDER BY places DESC, a.id",
        (state, town),
    ).fetchall()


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
