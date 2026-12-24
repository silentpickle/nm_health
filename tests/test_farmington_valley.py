# Copyright (c) 2026 nm_health contributors
"""Farmington Valley's town pages: every dated rating read, and anything unexpected noticed."""

from datetime import date
from pathlib import Path

import pytest

from nm_health.agencies import collect
from nm_health.agencies import farmington_valley as valley
from nm_health.agencies.forms import Page, Session, WrongPageError
from nm_health.statuses import Doors, meaning


def item(name: str, *paragraphs: str) -> str:
    """One place as the pages fold it."""
    body = "".join(f"<p>{paragraph}</p>" for paragraph in paragraphs)
    return (
        f'<div class="accordion-item"><a class="accordion-title"><button></button><span>{name}</span></a>'
        f'<div class="accordion-inner">{body}</div></div>'
    )


def town(name: str, *items: str) -> bytes:
    """A town's page."""
    link = f'<link rel="canonical" href="{valley.RATINGS_URL}{name}/" />'
    return f"<html><head>{link}</head><body>{''.join(items)}</body></html>".encode()


CAFE = item(
    "TEST CAFE",
    "1 MAIN ST",
    "<strong>Current Rating: A&#160;</strong>&#8211; 8<span>/11/2026</span>",
    "<span>History</span>",
    "<strong>U </strong>&#8211; 7 /2/2026",
    "B &#8211; 11/10/2025",
)


def fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: bytes | None = None, towns: tuple[str, ...] = ("avon",)
) -> collect.Saver:
    """Fetch the towns, each answered with its own page or the one given."""

    def send(_session: object, url: str, _form: object) -> Page:
        return Page(url, body or town(url.rstrip("/").rsplit("/", 1)[-1], CAFE))

    monkeypatch.setattr(Session, "_send", send)
    monkeypatch.setattr(valley, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(valley, "TOWNS", towns)
    monkeypatch.setattr(collect, "RETRY_WAITS", ())
    saver = collect.start(tmp_path / "agency", "test", 1, 0)
    valley.fetch(saver, date(2025, 1, 1))
    return saver


def read(saver: collect.Saver) -> list[tuple[str, str, str]]:
    """Each visit's name, result and date."""
    return [(visit.name, visit.result, visit.date) for visit in valley.read(saver.folder)]


def test_history_read_with_dates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The current rating and each earlier one, with stray blanks in dates ignored."""
    assert read(fetched(tmp_path, monkeypatch)) == [
        ("TEST CAFE", "A", "2026-08-11"),
        ("TEST CAFE", "U", "2026-07-02"),
        ("TEST CAFE", "B", "2025-11-10"),
    ]


def test_each_kitchen_apart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One item with two kitchens gives two places."""
    both = item(
        "TEST CLUB",
        "1 MAIN ST",
        "Main Kitchen:",
        "Current rating: A &#8211; 6/18/2026",
        "Snack Bar",
        "Current Rating A &#8211; 6/19/2026",
    )
    saver = fetched(tmp_path, monkeypatch, town("avon", both))
    assert [name for name, _, _ in read(saver)] == ["TEST CLUB - Main Kitchen", "TEST CLUB - Snack Bar"]


def test_impossible_date_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A day no calendar has is named and left out, not guessed."""
    bad = item("TEST CAFE", "1 MAIN ST", "Current Rating: A &#8211; 1/2/2026", "History", "B &#8211; 8/72/2025")
    assert read(fetched(tmp_path, monkeypatch, town("avon", bad))) == [("TEST CAFE", "A", "2026-01-02")]
    assert "TEST CAFE has an impossible date" in capsys.readouterr().err


@pytest.mark.parametrize(
    "broken",
    [
        item("TEST CAFE", "1 MAIN ST", "Current Rating: A &#8211; 1/2/2026", "B on 1/1/2025"),
        item("TEST CAFE", "1 MAIN ST", "History", "B &#8211; 1/1/2025"),
        item("TEST CAFE", "1 MAIN ST"),
        CAFE + "<p>Current Rating: A &#8211; 1/2/2026</p>",
        "",
    ],
    ids=["unknown-line", "no-current-rating", "no-rating", "count-differs", "no-places"],
)
def test_surprising_page_stops(broken: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A line, a place, a count or a page that can't be read stops the fetch."""
    with pytest.raises(collect.SourceError):
        fetched(tmp_path, monkeypatch, town("avon", broken))


def test_another_town_is_wrong(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page for another town is not accepted."""
    with pytest.raises(WrongPageError):
        fetched(tmp_path, monkeypatch, town("canton", CAFE))


def test_places_apart_by_town(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The same name and address in two towns are two places."""
    saver = fetched(tmp_path, monkeypatch, towns=("avon", "canton"))
    visits = list(valley.read(saver.folder))
    assert len({visit.place_id for visit in visits}) == len(["avon", "canton"])
    assert {visit.city for visit in visits} == {"Avon", "Canton"}


def test_lowest_rating_not_a_closure() -> None:
    """A U is failing, and nothing says the place shut."""
    assert meaning(valley.STATUSES, "U").doors is Doors.UNKNOWN
