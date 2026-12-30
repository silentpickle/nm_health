# Copyright (c) 2026 nm_health contributors
"""The update run: whom it asks, in what order, and what happens when an agency fails."""

import json
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from nm_health import settings as settings_module
from nm_health.agencies import collect, commands, store, update
from nm_health.agencies.record import Agency, Visit
from nm_health.agencies.registry import AGENCIES
from nm_health.settings import Settings

NOW = datetime(2026, 3, 2, 12, tzinfo=UTC)
HOURS = 20
SERVERS = 2
SINCE = date(2026, 1, 1)
HAD = 10
Said = tuple[bool, str]


def _agency(name: str, url: str = "https://example.test/") -> Agency:
    return replace(AGENCIES["austin"], id=name, page_url=url)


def _fetched(raw_dir: Path, name: str, when: datetime, *urls: str) -> None:
    (raw_dir / name).mkdir()
    body = {"fetched_at": when.isoformat(), "files": [{"url": url} for url in urls]}
    (raw_dir / name / collect.MANIFEST).write_text(json.dumps(body), encoding="utf-8")


def test_longest_ago_first_and_recent_passed_over(tmp_path: Path) -> None:
    """One never fetched comes first; one fetched exactly the hours ago is due, a minute later isn't."""
    limit = NOW - timedelta(hours=HOURS)
    _fetched(tmp_path, "at_limit", limit)
    _fetched(tmp_path, "older", limit - timedelta(days=1))
    _fetched(tmp_path, "recent", limit + timedelta(minutes=1))
    agencies = [_agency(name) for name in ("recent", "at_limit", "older", "never")]
    assert [agency.id for agency in update.due(agencies, tmp_path, NOW, update.Wait(HOURS))] == [
        "never",
        "older",
        "at_limit",
    ]


def test_slow_agency_waits_its_own_hours(tmp_path: Path) -> None:
    """An agency that takes most of a day to ask is asked once a week, while the others are asked daily."""
    for name in ("daily", "weekly"):
        _fetched(tmp_path, name, NOW - timedelta(hours=HOURS))
    agencies = [_agency(name) for name in ("daily", "weekly")]
    wait = update.Wait(HOURS, {"weekly": HOURS + 1})
    assert [agency.id for agency in update.due(agencies, tmp_path, NOW, wait)] == ["daily"]
    assert len(update.due(agencies, tmp_path, NOW + timedelta(hours=1), wait)) == len(agencies)


def test_slow_agencies_are_real_ones() -> None:
    """Every agency given its own hours in config.toml is one we have, and waits longer than the rest."""
    settings = settings_module.load()
    assert dict(settings.agencies_slow_hours).keys() <= AGENCIES.keys()
    assert all(hours > settings.agencies_update_hours for _, hours in settings.agencies_slow_hours)


def test_agencies_on_one_server_share_a_line(tmp_path: Path) -> None:
    """By where the files came from; one agency on two servers joins both lines. A new one goes by its page."""
    _fetched(tmp_path, "one", NOW, "https://a.vendor.test/x")
    _fetched(tmp_path, "two", NOW, "https://other.test/x")
    _fetched(tmp_path, "both", NOW, "https://b.vendor.test/x", "https://other.test/y")
    _fetched(tmp_path, "apart", NOW, "https://alone.test/")
    agencies = [_agency(name) for name in ("one", "two", "apart", "both")]
    agencies.append(_agency("new", "https://www.alone.test/page"))
    assert sorted(sorted(line) for line in update.lines(agencies, tmp_path)) == [
        ["apart", "new"],
        ["both", "one", "two"],
    ]


def _command(asked: list[tuple[str, str]], fails: Callable[[str, str, int], bool]) -> update.Run:
    def answer(name: str, agency_id: str) -> Said:
        asked.append((name, agency_id))
        failed = fails(name, agency_id, asked.count((name, agency_id)))
        return not failed, "broke" if failed else "fine"

    return answer


def test_failure_leaves_the_others_and_is_tried_once_more() -> None:
    """The second try comes after the server's other agencies; a load isn't tried when the fetch failed."""
    asked: list[tuple[str, str]] = []
    said: list[str] = []
    outcome = update.run([["bad", "good"]], SERVERS, _command(asked, lambda _n, a, _t: a == "bad"), said.append)
    assert asked == [("fetch", "bad"), ("fetch", "good"), ("load", "good"), ("fetch", "bad")]
    assert (outcome.loaded, outcome.failed) == (["good"], {"bad": "broke"})
    assert [line.endswith("stopped: broke") for line in said] == [True, False, True]


def test_second_try_that_works_is_no_failure() -> None:
    """What the first try said is forgotten."""
    asked: list[tuple[str, str]] = []
    outcome = update.run(
        [["slow"]], SERVERS, _command(asked, lambda n, _a, time: (n, time) == ("fetch", 1)), lambda _line: None
    )
    assert (outcome.loaded, outcome.failed) == (["slow"], {})


def test_command_reports_its_last_words() -> None:
    """An agency we don't have is refused by the command itself, which runs by itself."""
    good, said = update.command("load", "nowhere")
    assert not good
    assert "no agency nowhere" in said


def test_second_download_of_an_agency_refused(tmp_path: Path) -> None:
    """While one runs; afterwards the next may."""
    folder = tmp_path / "raw" / "austin"
    with collect.alone(folder), pytest.raises(collect.SourceError, match="another download"), collect.alone(folder):
        pytest.fail("two at once")
    with collect.alone(folder):
        pass


@pytest.fixture
def loaded(tmp_path: Path) -> Settings:
    """Ten inspections in the database."""
    made = replace(settings_module.load(), agencies_raw_dir=tmp_path, agencies_db=tmp_path / "one.db")
    commands.load(_showing(tmp_path, HAD), made, SINCE)
    return made


def _showing(raw_dir: Path, count: int) -> Agency:
    """An agency whose last download holds this many inspections."""
    first = Visit(id="", place_id="7", name="Blue Cafe", address="1 Main St", date="2026-02-02", result="Pass")
    if not (raw_dir / "austin").exists():
        _fetched(raw_dir, "austin", NOW)
    word = next(iter(AGENCIES["austin"].statuses))
    visits = [replace(first, id=str(n), result=word) for n in range(count)]
    return replace(AGENCIES["austin"], read=lambda _folder: iter(visits))


@pytest.mark.parametrize(("count", "refused"), [(7, False), (6, True)], ids=["at_least_share", "below_least_share"])
def test_big_loss_refused(loaded: Settings, count: int, *, refused: bool) -> None:
    """A source that answers with little doesn't replace what we have, unless a person says so."""
    made = replace(loaded, agencies_least_share=0.7)
    agency = _showing(made.agencies_raw_dir, count)
    if refused:
        with pytest.raises(store.LoadError, match="--anyway"):
            commands.load(agency, made, SINCE)
    assert f"{count} inspections" in commands.load(agency, made, SINCE, anyway=refused)[0]


def test_update_ends_badly_when_one_failed(
    loaded: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """So whatever runs it every day can tell; the failure and quiet agencies are named at the end."""
    monkeypatch.setattr(settings_module, "load", lambda: loaded)
    monkeypatch.setattr(update, "command", lambda _name, agency_id: (agency_id != "chicago", "words"))
    monkeypatch.setattr(sys, "argv", ["nm-health", "agencies", "update", "austin", "chicago"])
    from nm_health import cli  # noqa: PLC0415 - reads the arguments set above

    with pytest.raises(SystemExit) as ended:
        cli.main()  # type: ignore[no-untyped-call]
    assert ended.value.code == 1
    said = capsys.readouterr().out
    assert "1 updated, 1 failed\n  chicago: words\n" in said
    assert "gone quiet" in said or "days before we asked" in said
