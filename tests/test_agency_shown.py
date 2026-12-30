# Copyright (c) 2026 nm_health contributors
"""Another agency's rows under the site's own rules: the year strip, its legend, and closures with what followed."""

import re
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from nm_health import settings as settings_module
from nm_health.agencies import shown, store, web
from nm_health.agencies.record import Visit
from nm_health.agencies.registry import AGENCIES
from nm_health.settings import Settings
from tests.test_agency_pages import OK, ask

COUNTY = "san-bernardino-county"
SHUT, REOPENED, UNGRADED = (
    "13 Permit Suspended / Facility Closed",
    "15 Permit Reinstated / Facility Re-opened",
    "No overall result given",
)
CAFE = Visit(id="", place_id="FA1", name="Test Cafe", address="1 Main St", date="", result="")
PLACE = f"/{COUNTY}/place/test-cafe-fa1"


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Settings:
    """An empty database, on a known day."""
    monkeypatch.setattr(web, "today_utc", lambda: datetime(2026, 3, 20, 12, tzinfo=UTC))
    return replace(settings_module.load(), agencies_db=tmp_path / "one.db")


def _load(made: Settings, *results: tuple[str, str]) -> None:
    """The cafe's (day, result) visits; ones on the same day in the order given."""
    visits = [replace(CAFE, id=str(n), date=day, result=word, order=str(n)) for n, (day, word) in enumerate(results)]
    conn = store.connect(made.agencies_db)
    store.load(conn, AGENCIES[COUNTY], visits, "now")
    conn.close()


@pytest.mark.parametrize(
    ("results", "said"),
    [
        ([("2026-03-02", SHUT), ("2026-03-04", REOPENED)], f"Closed Mar 2, 2026. Open again by Mar 4, 2026: {REOPENED}."),
        ([("2026-03-02", SHUT), ("2026-03-02", REOPENED)], f"Closed Mar 2, 2026, and open again the same day: {REOPENED}."),
        ([("2026-03-02", SHUT), ("2026-03-04", UNGRADED)], "Closed Mar 2, 2026. No later result on file; it may be open again."),
        ([("2026-03-02", "A"), ("2026-03-02", SHUT)], "Closed Mar 2, 2026. No later result on file; it may be open again."),
    ],
    ids=["reopened_later", "reopened_same_day", "ungraded_visit_after", "closed_after_a_pass"],
)  # fmt: skip
def test_closure_with_what_followed(made: Settings, results: list[tuple[str, str]], said: str) -> None:
    """Only a result that lets the place open ends a closure, in the agency's own order within a day."""
    _load(made, *results)
    status, page = ask(made, PLACE)
    assert status == OK
    assert said in page
    assert shown.SOONER in page


def test_no_closure_says_nothing_of_closures(made: Settings) -> None:
    """A place with none on file isn't said to have had none."""
    _load(made, ("2026-03-02", "A"))
    assert "Closures on file" not in ask(made, PLACE)[1]


def test_strip_on_every_list(made: Settings) -> None:
    """The place's year stands beside it in its county's list and in a search."""
    _load(made, ("2026-03-02", SHUT), ("2026-03-18", UNGRADED))
    for path, query in ((f"/{COUNTY}/", ""), ("/search", "q=cafe")):
        [row] = re.findall(r'<li><a class="row".*?</li>', ask(made, path, query)[1])
        assert re.findall(r'<i class="(\w+)">', row) == ["r", "n2"]


def test_legend_shows_only_what_the_agency_says() -> None:
    """An agency without grades has no colours to explain, and an empty week is never called uninspected."""
    assert [label for _, label in shown.legend(AGENCIES["dayton"])] == ["No grade given", shown.NOTHING_LABEL]
    assert "Closed" in dict(shown.legend(AGENCIES[COUNTY])).values()


@pytest.mark.parametrize("path", web.STYLES)
def test_styles_served(made: Settings, path: str) -> None:
    """The site's styles and the few these pages add."""
    status, text = ask(made, path)
    assert (status, ".strip" in text) == (OK, True)
