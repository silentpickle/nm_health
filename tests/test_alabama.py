# Copyright (c) 2026 nm_health contributors
"""Alabama: the county search for latest scores, and the state's list of closings."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import alabama, collect, forms
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError

DAY = date(2026, 3, 2)
COUNTY = 32
Form = dict[str, str]
Listed = tuple[str, str, str, str]  # name, street, score, day
CAFE: Listed = ("TEST CAFE", "1 MAIN ST", "97", "2/3/2026")
CAMP: Listed = ("TEST CAMPGROUND", "2 LAKE RD", "98", "2/4/2026")


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day, asking about one county."""
    monkeypatch.setattr(alabama, "today_utc", lambda: datetime(DAY.year, DAY.month, DAY.day, tzinfo=UTC))
    monkeypatch.setattr(alabama, "COUNTIES", (COUNTY, *alabama.OWN_AGENCIES))
    monkeypatch.setattr(alabama, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0,))
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _form(county: str = "", kind: str = "All", content: str = "") -> Page:
    selects = "".join(
        f"<select name='{name}'><option selected value='{value}'>x</option></select>"
        for name, value in ((alabama.COUNTY_FIELD, county), (alabama.TYPE_FIELD, kind))
    )
    body = f"<html><body><form><input name='seen' value='1'/>{selects}{content}</form></body></html>"
    return Page(alabama.SEARCH_URL, body.encode())


def _cell(number: int, place: Listed) -> str:
    name, street, score, day = place
    part = f"ctl00_ContentPlaceHolder1_DtList_ctl{number:02d}_"
    shown = (("LblEst", name), ("Label1", "Eutaw"), ("Label2", "35462-"), ("LblScore", score), ("LblInDt", day))
    spans = "".join(f"<span id='{part}{key}'>{value}</span><br>" for key, value in shown)
    return f"<tr><td><font><a id='{part}LnkAdd' href='#'>{street}</a>{spans}</font></td></tr>"


def _listed(form: Form, *places: Listed, total: int | None = None) -> Page:
    cells = "".join(_cell(number, place) for number, place in enumerate(places))
    count = len(places) if total is None else total
    content = (
        f"<span id='ctl00_ContentPlaceHolder1_LblRecordNumber'>Total Number:  {count:,}</span>"
        f"<table id='ctl00_ContentPlaceHolder1_DtList'>{cells}</table>"
    )
    return _form(form[alabama.COUNTY_FIELD], form[alabama.TYPE_FIELD], content)


def _entry(name: str, street: str, day: str = "02/05/2026", purpose: str = "Complete lack of hot water") -> str:
    dated = f"{day}<br>" if day else ""
    return f"<p>{name}<br>{street}<br>Eutaw, AL 35462<br>{dated}Purpose: {purpose}</p>"


def _closings(*entries: str) -> Page:
    body = (
        "<html><body><div><h2>Food Establishments</h2>"
        f"{''.join(entries)}<p><a href='#top'>back to top</a></p><a id='hm'></a><h2>Lodging Facilities</h2>"
        f"{_entry('TEST INN', '9 ROOM RD')}</div></body></html>"
    )
    return Page(alabama.CLOSINGS_URL, body.encode())


def _no_match() -> HTTPError:
    return HTTPError(alabama.SEARCH_URL, alabama.NO_MATCH_STATUS, "error", Message(), None)


def _site(monkeypatch: pytest.MonkeyPatch, search: Callable[[Form], Page], closings: Page) -> list[str]:
    """Answer the searches with search(form); returns the types of the searches sent."""
    sent: list[str] = []

    def send(_session: object, url: str, form: bytes | None) -> Page:
        if url == alabama.CLOSINGS_URL:
            return closings
        if form is None:
            return _form()
        filled = {name: values[0] for name, values in parse_qs(form.decode()).items()}
        sent.append(f"{filled[alabama.COUNTY_FIELD]} {filled[alabama.TYPE_FIELD]}")
        return search(filled)

    monkeypatch.setattr(forms.Session, "_send", send)
    return sent


def _places(*every: Listed, camps: tuple[Listed, ...] = ()) -> Callable[[Form], Page]:
    def search(form: Form) -> Page:
        if form[alabama.TYPE_FIELD] == "All":
            return _listed(form, *every)
        if not camps:
            raise _no_match()
        return _listed(form, *camps)

    return search


def test_camps_and_own_counties_left_out(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Camps are dropped, and Jefferson and Mobile are never asked about."""
    search = _places(CAFE, CAMP, camps=(CAMP,))
    sent = _site(monkeypatch, search, _closings(_entry("OTHER DINER", "5 OAK ST")))
    alabama.fetch(saver, DAY)
    assert sent == [f"{COUNTY} All", f"{COUNTY} Camp"]
    scored, closed = alabama.read(saver.folder)
    assert (scored.name, scored.date, scored.score, scored.result) == (
        "TEST CAFE",
        "2026-02-03",
        "97",
        alabama.SATISFACTORY,
    )
    assert (scored.address, scored.city, scored.zip) == ("1 MAIN ST", "Eutaw", "35462")
    assert closed.name == "OTHER DINER"


def test_county_without_camps(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The site's error answer to a camp search means there are none."""
    _site(monkeypatch, _places(CAFE), _closings(_entry("OTHER DINER", "5 OAK ST")))
    alabama.fetch(saver, DAY)
    assert [visit.name for visit in alabama.read(saver.folder)] == ["TEST CAFE", "OTHER DINER"]


def test_stopped_fetch_asks_no_county_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """What was saved today is reused."""
    closings = _closings(_entry("OTHER DINER", "5 OAK ST"))
    _site(monkeypatch, _places(CAFE), closings)
    alabama.fetch(saver, DAY)
    again = collect.start(saver.folder.with_name("agency"), "archiver/1", 1, 0)
    sent = _site(monkeypatch, _places(CAFE), closings)
    alabama.fetch(again, DAY)
    assert sent == []


def test_failed_county_search_stops_fetch(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every county has places, so an error answer is not an empty county."""

    def search(_form: Form) -> Page:
        raise _no_match()

    _site(monkeypatch, search, _closings())
    with pytest.raises(WrongPageError):
        alabama.fetch(saver, DAY)


def test_count_that_differs_stops_fetch(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The rows must be as many as the page says."""
    _site(monkeypatch, lambda form: _listed(form, CAFE, total=2), _closings())
    with pytest.raises(SourceError, match="got 1 rows and the site says 2"):
        alabama.fetch(saver, DAY)


def test_another_countys_page_is_refused(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page that shows another county than asked is not taken."""
    _site(monkeypatch, lambda form: _listed({**form, alabama.COUNTY_FIELD: "1"}, CAFE), _closings())
    with pytest.raises(WrongPageError, match="shown another"):
        alabama.fetch(saver, DAY)


@pytest.mark.parametrize(
    ("score", "result"),
    [
        ("100", alabama.SATISFACTORY),
        ("85", alabama.SATISFACTORY),
        ("84", alabama.FOLLOW_UP),
        ("70", alabama.FOLLOW_UP),
        ("69", alabama.REINSPECTION),
        ("60", alabama.REINSPECTION),
        ("59", alabama.BELOW_60),
        ("", alabama.NO_RESULT),
    ],
)
def test_score_band_words(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, score: str, result: str) -> None:
    """Each score reads as the state's rule for it, at both edges."""
    place = ("TEST CAFE", "1 MAIN ST", score, "2/3/2026")
    _site(monkeypatch, _places(place), _closings(_entry("OTHER DINER", "5 OAK ST")))
    alabama.fetch(saver, DAY)
    assert next(iter(alabama.read(saver.folder))).result == result


def test_alike_rows_one_or_two(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Identical rows are one; two scores for one name, street and day are both kept."""
    other = ("TEST CAFE", "1 MAIN ST", "80", "2/3/2026")
    _site(monkeypatch, _places(CAFE, CAFE, other), _closings(_entry("OTHER DINER", "5 OAK ST")))
    alabama.fetch(saver, DAY)
    cafes = [visit for visit in alabama.read(saver.folder) if visit.name == "TEST CAFE"]
    assert sorted(visit.score for visit in cafes) == ["80", "97"]
    assert len({visit.id for visit in cafes}) == len(cafes)
    assert len({visit.place_id for visit in cafes}) == 1


def test_closing_matched_to_scored_place(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Small differences in writing still match; another name or street makes a place of its own."""
    place = ("The Test Cafe, LLC", "1 North Main Street", "97", "2/3/2026")
    closings = _closings(
        _entry("Test Cafe", "1 N Main St, Suite 4"),
        _entry("Test Cafe", "2 N Main St"),
        _entry("Test Cafe Truck", "1 N Main St"),
    )
    _site(monkeypatch, _places(place), closings)
    alabama.fetch(saver, DAY)
    scored, *closed = alabama.read(saver.folder)
    matched = [visit for visit in closed if visit.place_id == scored.place_id]
    assert [(visit.name, visit.result, visit.date) for visit in matched] == [
        (scored.name, alabama.CLOSING, "2026-02-05")
    ]
    assert [f.text for f in matched[0].findings] == ["Purpose: Complete lack of hot water"]
    assert len({visit.place_id for visit in closed} - {scored.place_id}) == len(closed) - 1


def test_undated_closing_saved_and_counted(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An entry with no day is no visit, and the fetch says so; lodging is left out."""
    closings = _closings(_entry("NO DAY DINER", "5 OAK ST", day=""))
    _site(monkeypatch, _places(CAFE), closings)
    alabama.fetch(saver, DAY)
    assert "1 closing(s) with no date" in capsys.readouterr().err
    assert [visit.name for visit in alabama.read(saver.folder)] == ["TEST CAFE"]
    [row] = collect.saved_rows(saver.folder, "closings")
    assert row["Name"] == "NO DAY DINER"


@pytest.mark.parametrize(
    "entries",
    [(), ("<p>TEST CAFE<br>Purpose: no town</p>",), ("<div>Purpose: not in a paragraph</div>",)],
    ids=["none", "no_town", "not_paragraph"],
)
def test_unreadable_closings_stop_fetch(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, entries: tuple[str, ...]
) -> None:
    """A list we can't read whole stops the fetch."""
    _site(monkeypatch, _places(CAFE), _closings(*entries))
    with pytest.raises(SourceError):
        alabama.fetch(saver, DAY)
