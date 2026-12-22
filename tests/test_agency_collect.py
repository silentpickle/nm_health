# Copyright (c) 2026 nm_health contributors
"""Fetching: paging, retries, and never replacing a good download with an unfinished one."""

import gzip
import json
import urllib.parse
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError

import pytest

from nm_health.agencies import collect

LAYER = "https://example.test/layer/1"
SERVER_DOWN, NOT_FOUND = 503, 404


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver that never waits between tries."""
    monkeypatch.setattr(collect, "RETRY_SECONDS", 0)
    return collect.start(tmp_path / "agency", "test", 1, 0)


def answers(monkeypatch: pytest.MonkeyPatch, reply: Callable[[dict[str, str], str], object]) -> list[str]:
    """Answer every download with reply(query, url) as JSON; returns the addresses asked for."""
    asked: list[str] = []

    def download(url: str, *_rest: object) -> bytes:
        asked.append(url)
        return json.dumps(reply(dict(urllib.parse.parse_qsl(url.partition("?")[2])), url)).encode()

    monkeypatch.setattr(collect, "download", download)
    return asked


def failing(monkeypatch: pytest.MonkeyPatch, code: int, times: int) -> list[str]:
    """Fail this many downloads with an HTTP status, then answer."""
    asked: list[str] = []

    def download(url: str, *_rest: object) -> bytes:
        asked.append(url)
        if len(asked) <= times:
            raise HTTPError(url, code, "no", Message(), None)
        return b"done"

    monkeypatch.setattr(collect, "download", download)
    return asked


def test_socrata_pages_until_short_page(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pages are asked for until one comes back short."""
    monkeypatch.setattr(collect, "SOCRATA_PAGE", 2)
    rows = [{"n": n} for n in range(5)]
    asked = answers(monkeypatch, lambda q, _: rows[int(q["$offset"]) :][: int(q["$limit"])])
    collect.save_socrata(saver, "https://example.test/x.json", "rows", columns="n")
    assert list(collect.saved_rows(saver.folder, "rows")) == rows
    assert len(asked) == len(["0-1", "2-3", "4"])


def test_arcgis_pages_by_row_number(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each page starts after the last row number, gaps or not."""
    ids = [3, 8, 11]

    def reply(query: dict[str, str], _url: str) -> object:
        if "where" not in query:
            return {"fields": [{"name": "FID", "type": "esriFieldTypeOID"}]}
        last = int(query["where"].rpartition(">")[2])
        page = [n for n in ids if n > last][:2]
        return {"features": [{"attributes": {"FID": n}, "geometry": {"x": n}} for n in page]}

    answers(monkeypatch, reply)
    collect.save_arcgis(saver, LAYER, "rows", columns="A")
    assert [row["FID"] for row in collect.saved_rows(saver.folder, "rows")] == ids


def test_error_answer_is_not_rows(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An error sent as a normal answer stops the fetch."""
    answers(monkeypatch, lambda *_: {"error": {"code": 400}})
    with pytest.raises(collect.SourceError, match="not rows"):
        collect.save_socrata(saver, "https://example.test/x.json", "rows", columns="n")


def test_server_trouble_tried_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A server that recovers within the tries is no failure."""
    asked = failing(monkeypatch, SERVER_DOWN, collect.TRIES - 1)
    assert saver.get("https://example.test/a", "a") == b"done"
    assert len(asked) == collect.TRIES


def test_lasting_server_trouble_raises(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A server that stays down raises its own error."""
    failing(monkeypatch, SERVER_DOWN, collect.TRIES)
    with pytest.raises(HTTPError):
        saver.get("https://example.test/a", "a")


def test_refusal_not_tried_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """'Not found' or 'forbidden' is taken at its word."""
    asked = failing(monkeypatch, NOT_FOUND, 1)
    with pytest.raises(HTTPError):
        saver.get("https://example.test/a", "a")
    assert len(asked) == 1


def test_unfinished_fetch_leaves_last_one(tmp_path: Path) -> None:
    """The last complete download stays until the next one is complete."""
    folder = tmp_path / "agency"
    first = collect.start(folder, "test", 1, 0)
    first.keep(b"good", "a", "https://example.test/a")
    collect.finish(first, folder)
    collect.start(folder, "test", 1, 0).keep(b"half", "a", "https://example.test/a")
    assert gzip.decompress((folder / "a.gz").read_bytes()) == b"good"
    assert collect.fetched_at(folder)


def test_csv_row_of_wrong_length_stops(tmp_path: Path) -> None:
    """A shifted row is never read into the wrong columns."""
    (tmp_path / "x.csv.gz").write_bytes(gzip.compress(b"a,b\n1,2\n3\n"))
    with pytest.raises(collect.SourceError, match="line 3"):
        list(collect.saved_csv(tmp_path, "x.csv"))


def test_moment_becomes_local_day() -> None:
    """The same moment is a different day in UTC and New York."""
    just_after_midnight_utc = 1_767_139_260_000  # 2025-12-31 00:01 UTC
    row = {"on": just_after_midnight_utc}
    assert collect.epoch_day(row, "on") == "2025-12-31"
    assert collect.local_day(row, "on", "America/New_York") == "2025-12-30"
