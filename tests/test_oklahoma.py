# Copyright (c) 2026 nm_health contributors
"""Oklahoma: each county's pages of places, then each place's inspections."""

import gzip
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, oklahoma
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError
from tests.agency_samples import saved_sample

SINCE = date(2026, 1, 1)
CLEAN = ("3/2/2026", "")
ORANGE = " style='background-color:#EB8D29;'"
FULL_PAGE = oklahoma.PAGE_ROWS
NAMES = [f"TEST CAFE {number:02d}" for number in range(1, FULL_PAGE + 3)]


def _html(body: str, chosen: str = "0") -> Page:
    options = "".join(
        f"<option value='{number}'{' selected' if number == chosen else ''}>{name}</option>"
        for number, name in (("0", "SELECT COUNTY"), ("1", "Adair"), ("72", "Tulsa"))
    )
    form = (
        "<form action='./'><input type='hidden' name='__VIEWSTATE' value='state'>"
        f"<select name='cmbCounties'>{options}</select><input type='text' name='txtSearch'>"
        f"<input type='submit' name='cmdSearch' value='Find'>{body}</form>"
    )
    return Page(oklahoma.URL, f"<html><body>{form}</body></html>".encode())


def _link(target: str, text: str) -> str:
    return f"<a href=\"javascript:__doPostBack('{target}','')\">{text}</a>"


def _list(names: list[str], pager: tuple[str, ...] = ("[1]",), county: str = "ADAIR") -> Page:
    rows = "".join(
        f"<tr class='dgText'><td>\t{name}</td><td>1 MAIN ST</td><td>STILWELL</td><td>74960</td><td>{county}</td>"
        f"<td>{_link(f'place:{name}', 'Details')}</td></tr>"
        for name in names
    )
    shown = " ".join(
        f"<span>{item[1:-1]}</span>" if item.startswith("[") else _link(f"page:{item}", item) for item in pager
    )
    table = (
        f"<table id='dgRestaurants'><tr class='dgTitles'><th>Name</th></tr>{rows}"
        f"<tr class='dgPager'><td colspan='6'>{shown}</td></tr></table>"
    )
    return _html(table, chosen="1")


def _dated(day: str, *items: str) -> str:
    rows = [f"<tr class='dgText'><td class='vDates' colspan='2'>Inspection Date: {day}</td></tr>"]
    for item in items or ("",):
        text, _, note = item.partition("|")
        style = ORANGE if text.startswith("*") else ""
        rows.append(
            f"<tr class='dgText'{style}><td>{text.strip('*') or 'No violations reported'}</td>"
            f"<td>{note or '&nbsp;'}</td></tr>"
        )
    return "".join(rows)


def _detail(name: str, *dated: str) -> Page:
    header = "<tr class='dgTitles'><th>Violations</th><th>Notes</th></tr>"
    return _html(f"<span id='lblRestName'>{name}</span><table id='dgViolations'>{header}{''.join(dated)}</table>")


Reply = Callable[[str], Page]


def _replies(pages: dict[str, Page], details: dict[str, Page] | None = None) -> Reply:
    def reply(asked: str) -> Page:
        if asked.startswith("place:"):
            name = asked.removeprefix("place:")
            return (details or {}).get(name, _detail(name, _dated(CLEAN[0])))
        return pages[asked]

    return reply


def _site(monkeypatch: pytest.MonkeyPatch, reply: Reply) -> list[str]:
    asked: list[str] = []

    def send(_session: object, _url: str, form: bytes | None) -> Page:
        sent = parse_qs((form or b"").decode())
        what = sent.get("__EVENTTARGET", ["search" if form else "home"])[0]
        asked.append(what)
        if what == "home":
            return _html("")
        return reply(what)

    monkeypatch.setattr(forms.Session, "_send", send)
    return asked


def _one_page(*names: str) -> dict[str, Page]:
    return {"search": _list(list(names))}


TWO_PAGES = {
    "search": _list(NAMES[:FULL_PAGE], ("[1]", "2")),
    "page:2": _list(NAMES[FULL_PAGE:], ("1", "[2]")),
}


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A fetch on a made-up day, without pauses."""
    monkeypatch.setattr(oklahoma, "today_utc", lambda: datetime(2026, 3, 20, tzinfo=UTC))
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(oklahoma, "PAUSE_SECONDS", 0)
    return collect.start(tmp_path / "oklahoma", "test", 1, 0)


def _visits(saver: collect.Saver) -> list[tuple[str, int]]:
    return [(visit.id, len(visit.findings)) for visit in oklahoma.read(saver.folder)]


def _saved_text(saver: collect.Saver) -> str:
    return "".join(gzip.decompress(path.read_bytes()).decode() for path in saver.folder.glob("*.gz"))


def test_violations_highlight_and_clean(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Highlighted lines are serious, a clean inspection has none, and older ones are left out."""
    detail = _detail(
        "TEST CAFE",
        _dated("3/2/2026", "*Hands washed", "Floors clean"),
        _dated("1/5/2026"),
        _dated("12/31/2025"),
    )
    _site(monkeypatch, _replies(_one_page("TEST CAFE"), {"TEST CAFE": detail}))
    oklahoma.fetch(saver, SINCE)
    newer, older = sorted(oklahoma.read(saver.folder), key=lambda visit: visit.date, reverse=True)
    assert [(finding.text, finding.serious) for finding in newer.findings] == [
        ("Hands washed", True),
        ("Floors clean", False),
    ]
    assert (older.date, older.findings) == ("2026-01-05", ())
    assert (newer.place_id, newer.result) == ("test-cafe-1-main-st-74960-adair", oklahoma.NO_RESULT)


def test_private_note_redacted(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A phone or email in a note is not saved."""
    detail = _detail("TEST CAFE", _dated("3/2/2026", "Floors clean|Call 405-555-0100 or a@example.com"))
    _site(monkeypatch, _replies(_one_page("TEST CAFE"), {"TEST CAFE": detail}))
    oklahoma.fetch(saver, SINCE)
    assert "555-0100" not in _saved_text(saver)
    assert "a@example.com" not in _saved_text(saver)


def test_same_day_twice_gets_two_ids(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two places printed alike, and two dated lines of one day, are all kept apart."""
    detail = _detail("TEST CAFE", _dated("3/2/2026"), _dated("3/2/2026", "Floors clean"))
    _site(monkeypatch, _replies(_one_page("TEST CAFE", "TEST CAFE"), {"TEST CAFE": detail}))
    oklahoma.fetch(saver, SINCE)
    base = "test-cafe-1-main-st-74960-adair/2026-03-02"
    assert [visit_id for visit_id, _ in _visits(saver)] == [base, f"{base}/2"]


def test_every_page_and_not_tulsa(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each page is turned once and Tulsa County is never asked for."""
    asked = _site(monkeypatch, _replies(TWO_PAGES))
    oklahoma.fetch(saver, SINCE)
    assert len(_visits(saver)) == len(NAMES)
    assert asked.count("search") == 1
    assert asked.count("page:2") == 1


def test_next_block_follows_dots(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """After the last number shown, "..." leads on."""
    names = [f"TEST {number:02d}" for number in range(FULL_PAGE)]
    pages = {
        "search": _list(names, ("[1]", "...")),
        "page:...": _list(["TEST CAFE"], ("...", "1", "[2]")),
    }
    _site(monkeypatch, _replies(pages))
    oklahoma.fetch(saver, SINCE)
    assert len(_visits(saver)) == FULL_PAGE + 1


def test_county_with_nothing(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A list with no places is a normal answer."""
    _site(monkeypatch, _replies(_one_page()))
    oklahoma.fetch(saver, SINCE)
    assert _visits(saver) == []


@pytest.mark.parametrize(
    ("second", "raised"),
    [
        (_list(NAMES[:FULL_PAGE], ("1", "[2]")), SourceError),  # the same places again
        (_list(NAMES[FULL_PAGE:], ("1", "2", "[3]")), WrongPageError),
        (_list(NAMES[FULL_PAGE:], ("1", "[2]", "4")), SourceError),
        (_list(NAMES[FULL_PAGE:], ("1", "[2]", "3")), SourceError),  # a page that isn't last must be full
    ],
    ids=["repeats", "other_page", "jumps", "short_page"],
)
def test_pager_that_cannot_be_trusted(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, second: Page, raised: type[Exception]
) -> None:
    """A repeated, skipped or short page stops the fetch."""
    _site(monkeypatch, _replies({**TWO_PAGES, "page:2": second}))
    with pytest.raises(raised):
        oklahoma.fetch(saver, SINCE)


@pytest.mark.parametrize(
    ("pages", "details", "raised"),
    [
        ({"search": _list(["TEST CAFE"], county="TULSA")}, {}, WrongPageError),
        (_one_page("TEST CAFE"), {"TEST CAFE": _detail("OTHER CAFE", _dated("3/2/2026"))}, WrongPageError),
        (_one_page("TEST CAFE"), {"TEST CAFE": _html("<span id='lblRestName'>TEST CAFE</span>")}, SourceError),
    ],
    ids=["other_county", "other_place", "no_table"],
)
def test_wrong_or_broken_page(
    saver: collect.Saver,
    monkeypatch: pytest.MonkeyPatch,
    pages: dict[str, Page],
    details: dict[str, Page],
    raised: type[Exception],
) -> None:
    """A page for another county or place, or without its table, is never read."""
    _site(monkeypatch, _replies(pages, details))
    with pytest.raises(raised):
        oklahoma.fetch(saver, SINCE)


def test_stopped_fetch_continues_later(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """On a later day only the places not yet saved are asked for."""
    broken = {NAMES[-1]: _html("")}
    _site(monkeypatch, _replies(TWO_PAGES, broken))
    with pytest.raises(WrongPageError):
        oklahoma.fetch(saver, SINCE)
    monkeypatch.setattr(oklahoma, "today_utc", lambda: datetime(2026, 3, 22, tzinfo=UTC))
    asked = _site(monkeypatch, _replies(TWO_PAGES))
    again = collect.start(tmp_path / "oklahoma", "test", 1, 0)
    oklahoma.fetch(again, SINCE)
    assert [what for what in asked if what.startswith("place:")] == [f"place:{NAMES[-1]}"]
    assert len(_visits(again)) == len(NAMES)


def test_finished_county_keeps_its_places(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A fetch stopped after a county was finished takes its places along, and doesn't ask for them again."""
    _site(monkeypatch, _replies(TWO_PAGES))
    oklahoma.fetch(saver, SINCE)
    (saver.folder / f"{oklahoma.WINDOW}.gz").unlink()  # as if it stopped at the next county
    asked = _site(monkeypatch, _replies(TWO_PAGES))
    again = collect.start(tmp_path / "oklahoma", "test", 1, 0)
    oklahoma.fetch(again, SINCE)
    assert asked == ["home"]
    assert len(_visits(again)) == len(NAMES)


def test_county_short_of_places_stops_load(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A download that lost some of a county's places is never read as if they had closed."""
    _site(monkeypatch, _replies(TWO_PAGES))
    oklahoma.fetch(saver, SINCE)
    next(saver.folder.glob(f"{oklahoma.PLACE}-*")).unlink()
    with pytest.raises(SourceError, match=f"got {len(NAMES) - 1} rows and the site says {len(NAMES)}"):
        _visits(saver)


def test_next_fetch_asks_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """After a finished fetch, a later day asks for every place anew."""
    _site(monkeypatch, _replies(_one_page("TEST CAFE")))
    oklahoma.fetch(saver, SINCE)
    collect.finish(saver, tmp_path / "oklahoma")
    monkeypatch.setattr(oklahoma, "today_utc", lambda: datetime(2026, 3, 27, tzinfo=UTC))
    asked = _site(monkeypatch, _replies(_one_page("TEST CAFE")))
    oklahoma.fetch(collect.start(tmp_path / "oklahoma", "test", 1, 0), SINCE)
    assert asked == ["home", "search", "place:TEST CAFE"]


def test_real_sample_read(tmp_path: Path) -> None:
    """The saved real places read into visits."""
    visits = list(oklahoma.read(saved_sample("oklahoma", tmp_path)))
    assert {visit.result for visit in visits} == {oklahoma.NO_RESULT}
    assert any(finding.serious for visit in visits for finding in visit.findings)
    assert len({visit.id for visit in visits}) == len(visits)
