# Copyright (c) 2026 nm_health contributors
"""Baltimore's closings: the page's table for this year, and the declared table of an older year's PDF."""

import io
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pdfplumber
import pytest

from nm_health.agencies import baltimore_closures as baltimore
from nm_health.agencies import collect, forms
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.statuses import State, meaning
from tests.agency_samples import saved_sample

SINCE = date(2025, 12, 20)
PDF_URL = "https://s3.amazonaws.com/city/2025 Closures.pdf"
CHAR_WIDTH, LINE_HEIGHT = 5, 10
CAFE = ("TEST CAFE", "1 Main St., 21201", "Fire", "1/5/2026", "1/7/2026")


def _page(*rows: tuple[str, ...], year: int = 2026, links: str = "") -> Page:
    heading = "".join(f"<th>{title}</th>" for title in baltimore.PAGE_HEADINGS)
    body = "".join(f"<tr>{''.join(f'<td>{cell}</td>' for cell in row)}</tr>" for row in rows)
    table = f"<table><caption>Health Department's {year} Food Closures</caption><tr>{heading}</tr>{body}</table>"
    return Page(baltimore.URL, f"<html><body>{table}{links}</body></html>".encode())


def _link(address: str = PDF_URL, year: int = 2025) -> str:
    return f"<a href='{address}'>{year} Closures</a>"


@dataclass
class _PdfPage:
    chars: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _Pdf:
    """A made-up file: each cell's text is drawn under one mark, and the tree declares the table."""

    pages: list[_PdfPage]
    structure_tree: list[dict[str, Any]]


def _chars(text: str, mark: int, line: int) -> Iterator[dict[str, Any]]:
    for part, printed in enumerate(text.split("\n")):
        top = (line + part) * LINE_HEIGHT
        for at, char in enumerate(printed):
            left = mark * 200 + at * CHAR_WIDTH
            box = {"x0": left, "x1": left + CHAR_WIDTH, "top": top, "bottom": top + 8, "doctop": top}
            yield {"text": char, "mcid": mark, "upright": True, "size": 8, "height": 8, "width": CHAR_WIDTH, **box}


def _pdf(*rows: tuple[str, ...], loose: str = "") -> _Pdf:
    page = _PdfPage()
    declared = []
    mark = 0
    for line, row in enumerate((tuple(baltimore.PDF_HEADINGS), *rows)):
        cells = []
        for text in row:
            page.chars += _chars(text, mark, line * 3)
            cells.append({"type": "TD", "mcids": [mark]})
            mark += 1
        declared.append({"type": "TR", "page_number": 1, "children": cells})
    page.chars += _chars(loose, mark, 0)
    return _Pdf([page], [{"type": "Table", "children": declared}])


OLD = ("OLD CAFE", "3307-\n09", "", "Main St", "21201", "Rodent\ninfestation", "12/30/2025", "1/2/2026")
BEFORE = ("GONE CAFE", "2", "N", "Main St", "21201", "Fire", "3/1/2025", "OOB")


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A fetch on a made-up day, without pauses."""
    monkeypatch.setattr(baltimore, "today_utc", lambda: datetime(2026, 3, 20, tzinfo=UTC))
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(baltimore, "PAUSE_SECONDS", 0)
    return collect.start(tmp_path / "baltimore", "test", 1, 0)


def _site(monkeypatch: pytest.MonkeyPatch, page: Page, pdf: _Pdf | None = None) -> list[str]:
    asked: list[str] = []

    def send(_session: object, url: str, _form: bytes | None) -> Page:
        asked.append(url)
        return page if url == baltimore.URL else Page(url, b"%PDF made up")

    @contextmanager
    def opened(_body: io.BytesIO) -> Iterator[_Pdf]:
        yield pdf or _pdf(OLD, BEFORE)

    monkeypatch.setattr(forms.Session, "_send", send)
    monkeypatch.setattr(pdfplumber, "open", opened)
    return asked


def _fetched(saver: collect.Saver, since: date = SINCE) -> list[tuple[str, str, str]]:
    baltimore.fetch(saver, since)
    return sorted((visit.name, visit.date, visit.result) for visit in baltimore.read(saver.folder))


def test_page_and_older_pdf(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A closing and its reopening are two visits, from this year's page and from last year's PDF."""
    asked = _site(monkeypatch, _page(CAFE, links=_link()))
    assert _fetched(saver) == [
        ("OLD CAFE", "2025-12-30", "Closed"),
        ("OLD CAFE", "2026-01-02", "Approved to re-open"),
        ("TEST CAFE", "2026-01-05", "Closed"),
        ("TEST CAFE", "2026-01-07", "Approved to re-open"),
    ]
    assert asked == [baltimore.URL, PDF_URL.replace(" ", "%20")]
    old = next(visit for visit in baltimore.read(saver.folder) if visit.name == "OLD CAFE" and visit.kind == "Closure")
    assert (old.address, old.zip, old.findings[0].text) == ("3307-09 Main St", "21201", "Rodent infestation")


def test_closed_word_means_closed() -> None:
    """A closing is a closed place."""
    assert meaning(baltimore.STATUSES, baltimore.CLOSING).state is State.CLOSED


def test_window_within_the_year(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """No PDF is asked for when the dates don't reach an older year."""
    asked = _site(monkeypatch, _page(CAFE, links=_link()))
    assert len(_fetched(saver, date(2026, 1, 1))) == 2
    assert asked == [baltimore.URL]


@pytest.mark.parametrize(
    ("reopened", "words_shown"),
    [("", []), ("OOB", ["OOB"]), ("1/4/2026", []), ("4/1/2026", []), ("2/30/2026", ["2/30/2026"])],
    ids=["blank", "word", "before_closing", "in_future", "no_such_day"],
)
def test_no_believable_reopening(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, reopened: str, words_shown: list[str]
) -> None:
    """The closing stays alone, and only a word that isn't a bad date is shown."""
    _site(monkeypatch, _page((*CAFE[:4], reopened)))
    assert _fetched(saver, date(2026, 1, 1)) == [("TEST CAFE", "2026-01-05", "Closed")]
    [visit] = baltimore.read(saver.folder)
    assert [finding.note for finding in visit.findings[1:]] == words_shown


@pytest.mark.parametrize("reopened", ["1/5/2026", "3/20/2026"], ids=["same_day", "today"])
def test_reopening_on_the_edge(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, reopened: str) -> None:
    """A reopening on the closing's day or today counts."""
    _site(monkeypatch, _page((*CAFE[:4], reopened)))
    assert len(_fetched(saver, date(2026, 1, 1))) == 2


def test_undated_closing_counted(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A year typed short leaves the line out and says so."""
    _site(monkeypatch, _page(CAFE, ("BAD CAFE", "2 Main St.", "Fire", "1/8/206", "1/9/2026")))
    assert len(_fetched(saver, date(2026, 1, 1))) == 2
    assert "1 closing(s) left out" in capsys.readouterr().err


def test_too_many_undated(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A list mostly without dates is doubted."""
    bad = [("BAD CAFE", "2 Main St.", "Fire", "soon", "")] * (baltimore.MOST_UNDATED + 1)
    _site(monkeypatch, _page(CAFE, *bad))
    with pytest.raises(SourceError):
        baltimore.fetch(saver, date(2026, 1, 1))


def test_new_year_without_a_list_yet(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """In January the page may still show last year, with no list for the new one."""
    monkeypatch.setattr(baltimore, "today_utc", lambda: datetime(2027, 1, 3, tzinfo=UTC))
    _site(monkeypatch, _page(CAFE))
    assert len(_fetched(saver, date(2026, 1, 3))) == 2


@pytest.mark.parametrize("links", ["", _link("/media/document/2025closurespdf")], ids=["missing", "barred_by_robots"])
def test_old_year_without_a_usable_link(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, links: str) -> None:
    """An older year that can't be read stops the fetch, and /media/ is never asked for."""
    asked = _site(monkeypatch, _page(CAFE, links=links))
    with pytest.raises(SourceError):
        baltimore.fetch(saver, SINCE)
    assert asked == [baltimore.URL]


def test_wrong_page(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page without the list is never read."""
    _site(monkeypatch, Page(baltimore.URL, b"<html><body>Sorry</body></html>"))
    with pytest.raises(WrongPageError):
        baltimore.fetch(saver, SINCE)


@pytest.mark.parametrize(
    "broken",
    [
        lambda: _pdf(OLD, loose="EXTRA LINE"),
        lambda: _pdf(OLD[:-1]),
        lambda: _Pdf([_PdfPage()], []),
    ],
    ids=["text_outside", "short_row", "no_table"],
)
def test_pdf_that_does_not_check_out(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, broken: Callable[[], _Pdf]
) -> None:
    """A PDF whose declared table doesn't hold what it prints is refused."""
    _site(monkeypatch, _page(CAFE, links=_link()), broken())
    with pytest.raises(SourceError):
        baltimore.fetch(saver, SINCE)


def test_real_sample_read(tmp_path: Path) -> None:
    """The saved real lines read into closings and reopenings."""
    visits = list(baltimore.read(saved_sample("baltimore-city", tmp_path)))
    assert {visit.result for visit in visits} == {baltimore.CLOSING, baltimore.REOPENING}
    assert len({visit.id for visit in visits}) == len(visits)
