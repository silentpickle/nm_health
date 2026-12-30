# Copyright (c) 2026 nm_health contributors
"""Inspections a site stops showing are kept where it only shows recent ones, and quiet sources are named."""

import json
from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from nm_health.agencies import collect, commands, history, queries, store
from nm_health.agencies.collect import Saver, saved_json
from nm_health.agencies.record import Agency, Finding, Visit, always, never
from nm_health.agencies.registry import AGENCIES
from nm_health.agencies.salt_lake_county import NO_RESULT, REOPENED, SHUT
from nm_health.statuses import GOOD, status_table

SINCE = date(2026, 1, 1)
LISTED = "listed.json"
QUIET_DAYS = 30
STATUSES = status_table({"Pass": GOOD})
CITED = (Finding("Cold food at 50F", "3-501", "Milk.", serious=True),)


def _visit(number: str, day: str = "2026-03-02") -> Visit:
    return Visit(
        id=number, place_id="7", name="Blue Cafe", address="1 Main St", date=day, result="Pass", kind="Routine"
    )


def _read(folder: Path) -> Iterator[Visit]:
    for number, day in saved_json(folder, LISTED):
        yield replace(_visit(number, day), findings=CITED)


def _agency(rolls_off: Callable[[Visit], bool] = always) -> Agency:
    return replace(AGENCIES["austin"], read=_read, rolls_off=rolls_off)


def _download(folder: Path, agency: Agency, *shown: tuple[str, str]) -> int:
    """Save what the site shows now, as a fetch does; returns how many earlier inspections were carried over."""
    saver: Saver = collect.start(folder, "archiver/1", 1, 0)
    saver.keep(json.dumps(shown).encode(), LISTED, "https://example.test/")
    kept = history.carry_over(agency, saver, folder, SINCE)
    collect.finish(saver, folder)
    return kept


def test_vanished_inspection_kept_through_downloads(tmp_path: Path) -> None:
    """One that leaves a recent-only site stays, whole and marked, for as many downloads as follow."""
    folder, agency = tmp_path / "a", _agency()
    assert _download(folder, agency, ("1", "2026-02-01"), ("2", "2026-03-02")) == 0
    assert _download(folder, agency, ("2", "2026-03-02")) == 1
    assert _download(folder, agency, ("3", "2026-04-02")) == len(("1", "2"))
    found = {visit.id: visit for visit in history.read(agency, folder)}
    assert set(found) == {"1", "2", "3"}
    assert found["1"].kind == "Routine, no longer listed by the agency"
    assert found["1"].findings == CITED
    assert found["3"].kind == "Routine"


def test_inspection_listed_again_is_the_sites_own(tmp_path: Path) -> None:
    """One that comes back is read from the site, once."""
    folder, agency = tmp_path / "a", _agency()
    for shown in ([("1", "2026-02-01")], [("2", "2026-03-02")], [("1", "2026-02-01"), ("2", "2026-03-02")]):
        _download(folder, agency, *shown)
    assert [(visit.id, visit.kind) for visit in history.read(agency, folder)] == [("1", "Routine"), ("2", "Routine")]


def test_withdrawn_inspection_goes(tmp_path: Path) -> None:
    """Where a site keeps its history, one that vanishes was taken back by the agency, so it isn't republished."""
    folder, agency = tmp_path / "a", _agency(never)
    _download(folder, agency, ("1", "2026-02-01"), ("2", "2026-03-02"))
    assert _download(folder, agency, ("2", "2026-03-02")) == 0
    assert [visit.id for visit in history.read(agency, folder)] == ["2"]


@pytest.mark.parametrize(("day", "kept"), [("2026-01-01", 1), ("2025-12-31", 0)], ids=["first day", "day before"])
def test_only_the_window_is_carried(tmp_path: Path, day: str, kept: int) -> None:
    """Inspections older than the first day kept are let go."""
    folder, agency = tmp_path / "a", _agency()
    _download(folder, agency, ("1", day))
    assert _download(folder, agency, ("2", "2026-03-02")) == kept


def test_who_rolls_off() -> None:
    """Eight sites drop old inspections; Salt Lake County's drops only its closings and reopenings."""
    salt_lake = AGENCIES["salt-lake-county"]
    rolling = {agency.id for agency in AGENCIES.values() if agency.rolls_off(_visit("1"))}
    assert rolling == {
        "alabama",
        "beaumont",
        "evansville",
        "farmington-valley-ct",
        "kentucky",
        "long-beach",
        "mahoning-county",
        "monmouth-county",
    }
    said = {word: salt_lake.rolls_off(replace(_visit("1"), result=word)) for word in (SHUT, REOPENED, NO_RESULT)}
    assert said == {SHUT: True, REOPENED: True, NO_RESULT: False}


def test_quiet_sources_named_longest_first(tmp_path: Path) -> None:
    """A source is quiet when its newest inspection was more than the days allowed before we asked."""
    path = tmp_path / "inspections.db"
    conn = store.connect(path)
    asked = "2026-12-20T01:00:00+00:00"
    for name, day in (("edge", "2026-11-20"), ("late", "2026-11-19"), ("later", "2026-07-02")):
        store.load(conn, replace(_agency(), id=name, statuses=STATUSES), [_visit("1", day)], asked)
    conn.close()
    said = commands.quiet(queries.agencies(queries.open_read_only(path)), QUIET_DAYS)
    assert said == [
        "later: newest inspection 2026-07-02, 171 days before we asked on 2026-12-20",
        "late: newest inspection 2026-11-19, 31 days before we asked on 2026-12-20",
    ]
