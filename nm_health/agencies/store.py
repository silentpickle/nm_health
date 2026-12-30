# Copyright (c) 2026 nm_health contributors
"""One database for every agency. Loading an agency replaces its own rows, all or none, and touches no other's.

Why: docs/DESIGN.md#many-agencies-one-database
"""

import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from nm_health.agencies import towns
from nm_health.agencies.collect import slugged
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.agencies.subjects import subject_of
from nm_health.statuses import State, meaning, unlisted
from nm_health.viewmodel import REDACTED_EMAIL, redact

SCHEMA = """
CREATE TABLE IF NOT EXISTS agencies (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, area TEXT NOT NULL, places INTEGER NOT NULL,
    inspections INTEGER NOT NULL, first_day TEXT NOT NULL, last_day TEXT NOT NULL, fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS places (
    agency TEXT NOT NULL, id TEXT NOT NULL, slug TEXT NOT NULL, name TEXT NOT NULL, address TEXT NOT NULL,
    city TEXT NOT NULL, town TEXT NOT NULL, state_code TEXT NOT NULL, zip TEXT NOT NULL, lat REAL, lng REAL,
    latest_day TEXT NOT NULL,
    latest_result TEXT NOT NULL, inspections INTEGER NOT NULL, search TEXT NOT NULL,
    PRIMARY KEY (agency, id), UNIQUE (agency, slug)
);
CREATE INDEX IF NOT EXISTS places_latest ON places (agency, latest_day);
CREATE INDEX IF NOT EXISTS places_town ON places (town, state_code);
CREATE INDEX IF NOT EXISTS places_state ON places (state_code, town, latest_day);
CREATE TABLE IF NOT EXISTS inspections (
    agency TEXT NOT NULL, id TEXT NOT NULL, place_id TEXT NOT NULL, position INTEGER NOT NULL, day TEXT NOT NULL,
    kind TEXT NOT NULL, result TEXT NOT NULL, state TEXT NOT NULL, score TEXT NOT NULL, link TEXT NOT NULL,
    PRIMARY KEY (agency, id)
);
CREATE INDEX IF NOT EXISTS inspections_place ON inspections (agency, place_id, position);
CREATE INDEX IF NOT EXISTS inspections_state ON inspections (agency, state, day);
CREATE TABLE IF NOT EXISTS findings (
    agency TEXT NOT NULL, inspection_id TEXT NOT NULL, position INTEGER NOT NULL, code TEXT NOT NULL,
    text TEXT NOT NULL, note TEXT NOT NULL, serious INTEGER NOT NULL,
    PRIMARY KEY (agency, inspection_id, position)
);
CREATE TABLE IF NOT EXISTS subjects (
    agency TEXT NOT NULL, code TEXT NOT NULL, text TEXT NOT NULL, subject TEXT NOT NULL,
    PRIMARY KEY (agency, code, text)
);
"""
TABLES = ("subjects", "findings", "inspections", "places", "agencies")
RED_STATES = (State.CLOSED, State.FAILING)
NAMELESS = "Name not given"


class LoadError(Exception):
    """An agency's data can't be loaded; what was in the database stays."""


@dataclass(frozen=True)
class Loaded:
    """What a load put in, and what it left out."""

    places: int
    inspections: int
    last_day: str
    unlisted: dict[str, int]  # result words the agency's status table doesn't list -> inspections left out


def connect(path: Path) -> sqlite3.Connection:
    """The database, created on first use."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def slug_of(agency: Agency, visit: Visit) -> str:
    """'ihop-3141-10-206-05892': the name for people, the agency's number so no two places share it."""
    if agency.ids_are_slugs:
        return visit.place_id
    named = visit.place_id.startswith(slugged(visit.name))  # the agency numbers no places, so the id is the name
    return visit.place_id if named else slugged(visit.name, visit.place_id)


def newest_first(agency: Agency, visits: list[Visit]) -> list[Visit]:
    """By day, then the agency's own order; on a day with no order a failure comes before the re-inspection it got."""

    def key(visit: Visit) -> tuple[str, str, bool, str]:
        passed = meaning(agency.statuses, visit.result).state not in RED_STATES
        return visit.date, visit.order, passed, visit.id

    return sorted(visits, key=key, reverse=True)


def _by_place(visits: Iterable[Visit]) -> dict[str, list[Visit]]:
    places: dict[str, list[Visit]] = {}
    for visit in visits:
        places.setdefault(visit.place_id, []).append(visit)
    return places


def _with_towns(visits: list[Visit]) -> list[Visit]:
    """The visits with each town written one way, read off the end of the address where the agency runs them together."""
    reader = towns.Reader((v.address, v.zip) for v in visits if v.address and not v.city)
    split = [(v.address, towns.tidy(v.city)) if v.city else reader.split(v.address, v.zip) for v in visits]
    written = towns.one_writing(city for _, city in split)
    return [
        replace(v, address=address, city=written.get(towns.key(city), ""))
        for v, (address, city) in zip(visits, split, strict=True)
    ]


def _place_row(agency: Agency, visits: list[Visit], latest: Visit) -> tuple[object, ...]:
    """`latest` is the newest visit, with its town."""
    lat, lng = next(((v.lat, v.lng) for v in visits if v.lat is not None and v.lng is not None), (None, None))
    search = towns.searchable(f"{latest.name} {latest.address} {latest.city} {latest.zip}")
    where = (latest.address, latest.city, towns.key(latest.city), agency.state, latest.zip, lat, lng)
    summary = (latest.date, latest.result, len(visits), search)
    return (agency.id, latest.place_id, slug_of(agency, latest), latest.name, *where, *summary)


def _inspection_row(agency: Agency, position: int, v: Visit) -> tuple[object, ...]:
    state = meaning(agency.statuses, v.result).state.value
    return (agency.id, v.id, v.place_id, position, v.date, v.kind, v.result, state, v.score, v.link)


def _finding_row(agency: Agency, visit: Visit, position: int, f: Finding) -> tuple[object, ...]:
    return (agency.id, visit.id, position, f.code, redact(f.text), redact(f.note), int(f.serious))


def _insert(conn: sqlite3.Connection, table: str, rows: list[tuple[object, ...]]) -> None:
    if not rows:
        return
    marks = ", ".join("?" * len(rows[0]))
    conn.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)  # noqa: S608 - table is one of TABLES


def _public(visit: Visit) -> Visit:
    """The visit without anyone's email or phone in its name or address; some lists give only an email as the name."""
    name = redact(visit.name)
    return replace(visit, name=NAMELESS if name in ("", REDACTED_EMAIL) else name, address=redact(visit.address))


def _checked(agency: Agency, visits: Iterable[Visit]) -> tuple[list[Visit], dict[str, int]]:
    """Each different visit whose result the status table lists, and how many each other word left out."""
    found = list(dict.fromkeys(visits))  # some datasets repeat whole rows
    unknown = set(unlisted(agency.statuses, (v.result for v in found)))
    left_out = Counter(v.result for v in found if v.result in unknown)
    kept = [_public(v) for v in found if v.result not in unknown]
    if not kept:
        msg = f"{agency.id}: no inspections to load"
        raise LoadError(msg)
    return kept, dict(left_out)


def _sort_citations(conn: sqlite3.Connection, agency_id: str) -> None:
    """Say what each different rule the agency cited is about; one we don't know gets no row."""
    cited = conn.execute("SELECT DISTINCT code, text FROM findings WHERE agency = ?", (agency_id,)).fetchall()
    sorted_out = ((row["code"], row["text"], subject_of(row["code"], row["text"])) for row in cited)
    conn.execute("DELETE FROM subjects WHERE agency = ?", (agency_id,))
    _insert(conn, "subjects", [(agency_id, code, text, subject.value) for code, text, subject in sorted_out if subject])


def sort_again(conn: sqlite3.Connection) -> None:
    """Sort every loaded citation by the subject rules as they are now, without loading anything again."""
    with conn:
        for row in conn.execute("SELECT id FROM agencies").fetchall():
            _sort_citations(conn, row["id"])


def load(conn: sqlite3.Connection, agency: Agency, visits: Iterable[Visit], fetched_at: str) -> Loaded:
    """Replace the agency's rows with these visits, in one transaction."""
    kept, left_out = _checked(agency, visits)
    places = [newest_first(agency, found) for found in _by_place(kept).values()]
    days = [v.date for v in kept]
    summary = (len(places), len(kept), min(days), max(days), fetched_at)
    with conn:
        for table in TABLES:
            conn.execute(f"DELETE FROM {table} WHERE {'id' if table == 'agencies' else 'agency'} = ?", (agency.id,))  # noqa: S608
        _insert(conn, "agencies", [(agency.id, agency.name, agency.area, *summary)])
        newest = _with_towns([found[0] for found in places])
        _insert(conn, "places", [_place_row(agency, *found) for found in zip(places, newest, strict=True)])
        _insert(conn, "inspections", [_inspection_row(agency, n, v) for found in places for n, v in enumerate(found)])
        _insert(
            conn,
            "findings",
            [_finding_row(agency, v, n, f) for v in kept for n, f in enumerate(v.findings) if f.text or f.note],
        )
        _sort_citations(conn, agency.id)
    return Loaded(len(places), len(kept), max(days), left_out)
