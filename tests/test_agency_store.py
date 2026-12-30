# Copyright (c) 2026 nm_health contributors
"""The shared database: what is kept, left out, ordered and replaced when an agency is loaded."""

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from nm_health.agencies import queries, store
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.agencies.registry import AGENCIES
from nm_health.agencies.subjects import Subject
from nm_health.statuses import CLOSED, GOOD, status_table

FETCHED = "2026-12-20T00:00:00+00:00"
STATUSES = status_table({"Pass": GOOD, "Shut": CLOSED})


def agency(agency_id: str = "one") -> Agency:
    """A made-up agency whose fetch and read are never called."""
    return replace(AGENCIES["austin"], id=agency_id, statuses=STATUSES)


def visit(visit_id: str, date: str, result: str = "Pass", **other: object) -> Visit:
    """A visit to the same cafe unless told otherwise."""
    base = Visit(id=visit_id, place_id="7", name="Blue Cafe", address="1 Main St", date=date, result=result)
    return replace(base, **other)  # type: ignore[arg-type]


@pytest.fixture
def conn(tmp_path: Path) -> sqlite3.Connection:
    """An empty database in a folder that doesn't exist yet."""
    return store.connect(tmp_path / "new" / "inspections.db")


def column(conn: sqlite3.Connection, sql: str) -> list[object]:
    """The first column of every row."""
    return [row[0] for row in conn.execute(sql)]


def test_newest_inspection_comes_first(conn: sqlite3.Connection) -> None:
    """Inspections are numbered from the newest."""
    store.load(conn, agency(), [visit("a", "2026-01-01"), visit("c", "2026-03-01"), visit("b", "2026-02-01")], FETCHED)
    assert column(conn, "SELECT id FROM inspections ORDER BY position") == ["c", "b", "a"]
    assert column(conn, "SELECT latest_day FROM places") == ["2026-03-01"]


def test_same_day_reopening_follows_closure(conn: sqlite3.Connection) -> None:
    """With no order given, a pass on the day of a closure is the re-inspection."""
    store.load(conn, agency(), [visit("a", "2026-01-01"), visit("z", "2026-01-01", "Shut")], FETCHED)
    assert column(conn, "SELECT id FROM inspections ORDER BY position") == ["a", "z"]


def test_agency_order_beats_result_on_same_day(conn: sqlite3.Connection) -> None:
    """The agency's own order decides when it has one."""
    same_day = [visit("a", "2026-01-01", order="1"), visit("z", "2026-01-01", "Shut", order="2")]
    store.load(conn, agency(), same_day, FETCHED)
    assert column(conn, "SELECT id FROM inspections ORDER BY position") == ["z", "a"]


def test_unlisted_result_left_out_and_counted(conn: sqlite3.Connection) -> None:
    """A word nobody has looked up is left out, not guessed."""
    loaded = store.load(conn, agency(), [visit("a", "2026-01-01"), visit("b", "2026-02-01", "Odd word")], FETCHED)
    assert loaded == store.Loaded(1, 1, "2026-01-01", {"Odd word": 1})


def test_repeated_row_kept_once(conn: sqlite3.Connection) -> None:
    """Datasets that repeat whole rows load once."""
    assert store.load(conn, agency(), [visit("a", "2026-01-01")] * 2, FETCHED).inspections == 1


def test_clashing_ids_stop_load_and_keep_old_rows(conn: sqlite3.Connection) -> None:
    """Two different visits with one id stop the load and change nothing."""
    store.load(conn, agency(), [visit("old", "2026-01-01")], FETCHED)
    with pytest.raises(sqlite3.IntegrityError):
        store.load(conn, agency(), [visit("a", "2026-01-01"), visit("a", "2026-02-01")], FETCHED)
    assert column(conn, "SELECT id FROM inspections") == ["old"]


def test_nothing_to_load_keeps_old_rows(conn: sqlite3.Connection) -> None:
    """An empty download never empties an agency."""
    store.load(conn, agency(), [visit("old", "2026-01-01")], FETCHED)
    with pytest.raises(store.LoadError):
        store.load(conn, agency(), [], FETCHED)
    assert column(conn, "SELECT id FROM inspections") == ["old"]


def test_reload_replaces_only_that_agency(conn: sqlite3.Connection) -> None:
    """Other agencies' rows are untouched, even with the same ids."""
    store.load(conn, agency("one"), [visit("a", "2026-01-01")], FETCHED)
    store.load(conn, agency("two"), [visit("a", "2026-01-01")], FETCHED)
    store.load(conn, agency("one"), [visit("b", "2026-01-02")], FETCHED)
    assert column(conn, "SELECT agency || id FROM inspections ORDER BY 1") == ["oneb", "twoa"]


def test_contacts_removed_and_blank_findings_dropped(conn: sqlite3.Connection) -> None:
    """Phones and emails go, and so do findings with nothing in them."""
    found = (Finding("Call 505-555-0100"), Finding("", code="K1"), Finding("Fine", note="mail a@b.com"))
    store.load(conn, agency(), [visit("a", "2026-01-01", findings=found)], FETCHED)
    kept = " ".join(str(value) for row in conn.execute("SELECT text, note FROM findings") for value in row)
    assert len(column(conn, "SELECT text FROM findings")) == len(found) - 1
    assert "555" not in kept
    assert "a@b.com" not in kept


def test_nameless_place_says_so(conn: sqlite3.Connection) -> None:
    """A place the agency didn't name is shown as unnamed."""
    store.load(conn, agency(), [visit("a", "2026-01-01", name="")], FETCHED)
    assert column(conn, "SELECT name FROM places") == ["Name not given"]


def test_email_is_not_a_name(conn: sqlite3.Connection) -> None:
    """Some lists give an email where the name belongs: neither the name nor the address people see may hold it."""
    places = [
        visit("a", "2026-01-01", place_id="1", name="JO@CAFE.COM"),
        visit("b", "2026-01-01", place_id="2", name="Jo's Cart 505-555-0100", address="1 Main St jo@cafe.com"),
    ]
    store.load(conn, agency(), places, FETCHED)
    kept = [tuple(row) for row in conn.execute("SELECT name, slug, address FROM places ORDER BY id")]
    assert kept == [
        ("Name not given", "name-not-given-1", "1 Main St"),
        ("Jo's Cart [phone removed]", "jo-s-cart-phone-removed-2", "1 Main St [email removed]"),
    ]
    assert "cafe.com" not in " ".join(str(search) for search in column(conn, "SELECT search FROM places"))


def test_slug_names_place_once() -> None:
    """The name is added only when the agency's id doesn't already hold it."""
    assert store.slug_of(agency(), visit("a", "2026-01-01")) == "blue-cafe-7"
    assert store.slug_of(agency(), visit("a", "2026-01-01", place_id="blue-cafe-1-main-st")) == "blue-cafe-1-main-st"


HANDS = Finding("Hands clean and properly washed", "8")
ODD = Finding("Zzz")


def test_citations_sorted_on_load(conn: sqlite3.Connection) -> None:
    """Each different rule cited gets its subject once, and a wording nobody knows gets none."""
    visits = [visit("a", "2026-01-01", findings=(HANDS, ODD)), visit("b", "2026-02-01", findings=(HANDS,))]
    store.load(conn, agency(), visits, FETCHED)
    assert [tuple(row) for row in conn.execute("SELECT * FROM subjects")] == [("one", "8", HANDS.text, "Handwashing")]
    assert [tuple(row) for row in queries.unsorted_citations(conn)] == [("one", "", "Zzz", 1)]


def test_sorted_again_after_rules_change(conn: sqlite3.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    """New rules replace every agency's subjects, and touch nothing else."""
    for agency_id in ("one", "two"):
        store.load(conn, agency(agency_id), [visit("a", "2026-01-01", findings=(HANDS, ODD))], FETCHED)
    before = column(conn, "SELECT text FROM findings")
    monkeypatch.setattr(store, "subject_of", lambda _code, text: Subject.PESTS if text == ODD.text else None)
    store.sort_again(conn)
    found = conn.execute("SELECT agency, text, subject FROM subjects ORDER BY agency").fetchall()
    assert [tuple(row) for row in found] == [(name, "Zzz", "Pests and animals") for name in ("one", "two")]
    assert column(conn, "SELECT text FROM findings") == before


def test_places_counted_once_per_subject(conn: sqlite3.Connection) -> None:
    """A place cited twice about hands counts once, a bare count of violations never, and another agency's not at all."""
    count_only = Finding("Basic violations: 3")
    visits = [
        visit("a", "2026-01-01", findings=(HANDS, count_only)),
        visit("b", "2026-02-01", findings=(HANDS,)),
        visit("c", "2026-02-01", place_id="8", findings=(count_only,)),
    ]
    store.load(conn, agency("one"), visits, FETCHED)
    store.load(conn, agency("two"), [visit("a", "2026-01-01", place_id="8", findings=(HANDS,))], FETCHED)
    assert [tuple(row) for row in queries.subject_counts(conn, "one")] == [("Handwashing", 1)]
    assert [row["id"] for row in queries.find_places(conn, queries.Wanted(agency="one", subject="Handwashing"), 0)] == [
        "7"
    ]
    assert len(queries.find_places(conn, queries.Wanted(agency="one"), 0)) == len(("7", "8"))


def test_equal_rows_keep_one_order(conn: sqlite3.Connection) -> None:
    """Closures of one place on one day, and results given equally often, come in an order any database would give."""
    shut = [visit(name, "2026-01-01", "Shut", order=name) for name in ("a", "c", "b")]
    store.load(conn, agency(), [*shut, *(visit(name, "2025-12-31") for name in ("x", "y", "z"))], FETCHED)
    assert [row["id"] for row in queries.recent_closures(conn, "one")] == ["c", "b", "a"]
    assert [row["result"] for row in queries.result_counts(conn, "one")] == ["Pass", "Shut"]
