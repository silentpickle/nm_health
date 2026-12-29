# Copyright (c) 2026 nm_health contributors
"""SQLite search: query and status filters work together and independently."""

from pathlib import Path

import pytest

from nm_health.db.local_store import LocalStore


@pytest.mark.parametrize(
    ("query", "status", "expected"),
    [
        pytest.param("Cafe", "Closure", {"Closed Cafe"}, id="query_and_status"),
        pytest.param("Cafe", "", {"Closed Cafe", "Open Cafe"}, id="query_only"),
        pytest.param("", "Closure", {"Closed Cafe", "Closed Diner"}, id="status_only"),
        pytest.param("Diner", "Approved", set(), id="filters_exclude_all"),
        pytest.param("", "", {"Closed Cafe", "Open Cafe", "Closed Diner"}, id="no_filters"),
    ],
)
def test_search_filters(tmp_path: Path, query: str, status: str, expected: set[str]) -> None:
    """The result satisfies both filters, including no matches and unfiltered listings."""
    store = LocalStore(db_path=tmp_path / "search.db")
    for number, (name, result) in enumerate(
        [("Closed Cafe", "Closure Re-Inspection Required"), ("Open Cafe", "Approved"), ("Closed Diner", "Closure")],
        start=1,
    ):
        establishment_id = store.upsert_establishment(name, f"{number} MAIN ST NE")
        with store.get_connection() as conn:
            conn.execute("UPDATE establishments SET latest_status = ? WHERE id = ?", (result, establishment_id))
    assert {row["name"] for row in store.search_establishments(query, status)} == expected
