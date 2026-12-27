# Copyright (c) 2026 nm_health contributors
"""Long Beach's page of closures: names and addresses, missing reopenings, and a page that has changed."""

from datetime import date
from pathlib import Path

import pytest

from nm_health.agencies import collect, forms, long_beach
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.long_beach import HEADINGS, REOPENED, SHUT
from nm_health.agencies.record import Visit

CAFE = ("Test Cafe&nbsp;<br>1 Main St.", "12/2/26", "&nbsp;12/4/26", "No Hot Water")
BLANK = ("", "", "", "&nbsp;")


def _visits(
    folder: Path, monkeypatch: pytest.MonkeyPatch, *rows: tuple[str, ...], headings: tuple[str, ...] = HEADINGS
) -> list[Visit]:
    table = "".join(f"<tr>{''.join(f'<td>{cell}</td>' for cell in row)}</tr>" for row in (headings, *rows))
    body = f"<html><body><table>{table}</table></body></html>".encode()
    monkeypatch.setattr(forms.Session, "_send", lambda _session, url, _form: Page(url, body))
    monkeypatch.setattr(collect, "RETRY_WAITS", ())
    saver = collect.start(folder / "agency", "archiver/1", 1, 0)
    long_beach.fetch(saver, date(2026, 1, 1))
    return list(long_beach.read(saver.folder))


def test_closure_and_reopening(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One line gives a closing with its reason and a reopening without one; the blank last line gives nothing."""
    shut, reopened = _visits(tmp_path, monkeypatch, CAFE, BLANK)
    assert (shut.name, shut.address, shut.date, shut.result) == ("Test Cafe", "1 Main St.", "2026-12-02", SHUT)
    assert [finding.text for finding in shut.findings] == ["No Hot Water"]
    assert (reopened.place_id, reopened.date, reopened.result) == (shut.place_id, "2026-12-04", REOPENED)
    assert reopened.findings == ()
    assert reopened.order > shut.order


@pytest.mark.parametrize(
    ("printed", "name", "address"),
    [
        ("Test Truck", "Test Truck", ""),
        ("Test Meats<br>&amp; Market<br>1 Main St.", "Test Meats & Market", "1 Main St."),
    ],
    ids=["no address", "two-line name"],
)
def test_place_as_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, printed: str, name: str, address: str
) -> None:
    """The last of several lines is the address; a place that hasn't reopened has only its closing."""
    [visit] = _visits(tmp_path, monkeypatch, (printed, "12/2/26", "", "Vermin"))
    assert (visit.name, visit.address, visit.result) == (name, address, SHUT)


def test_impossible_or_short_line_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place reopened before it closed, or a line of another shape, stops the fetch."""
    with pytest.raises(SourceError, match="reopened before it closed"):
        _visits(tmp_path / "a", monkeypatch, (CAFE[0], "12/4/26", "12/2/26", "Vermin"))
    with pytest.raises(SourceError, match="isn't a closure"):
        _visits(tmp_path / "b", monkeypatch, CAFE[:2])


def test_changed_columns_stop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Dates under another heading would mean something else."""
    with pytest.raises(WrongPageError, match="now headed"):
        _visits(tmp_path, monkeypatch, CAFE, headings=("Restaurant", "Date Reopened", "Date Closed", "Reason"))
