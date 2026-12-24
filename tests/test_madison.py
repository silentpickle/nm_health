# Copyright (c) 2026 nm_health contributors
"""Madison and Dane County: the list of places, each one's inspections and what was cited."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, madison
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.statuses import CLOSED, meaning

TODAY, SINCE = date(2026, 3, 20), date(2026, 1, 1)
Form = dict[str, str]
CONTENT = madison.CONTENT
NONE_HELD = "There were no Inspections associated with Establishment"


def _page(body: str) -> Page:
    html = f"<html><body><form action='./Next.aspx'><input name='seen' value='1'/><div id='content'>{body}</div>"
    return Page(madison.URL, f"{html}</form></body></html>".encode())


def _button(number: str, text: str) -> str:
    return f"<a href=\"javascript:__doPostBack('{CONTENT}{number}','')\">{text}</a>"


def _listing(*places: tuple[str, str, str]) -> Page:
    rows = "".join(
        f"<tr><td>{_button(number, name)}</td><td>1 MAIN ST\nMADISON, WI 53703</td><td>{kind}</td></tr>"
        for number, name, kind in places
    )
    return _page(f"<table id='MainContent_tblEstablishment'><tr><th>Name</th></tr>{rows}</table>")


def _heading(name: str) -> str:
    return (
        f"<span id='MainContent_lblEstablishment'>{name} Inspection Report</span>"
        "<span id='MainContent_lblAddress'>1 MAIN ST MADISON, WI 53703</span>"
    )


def _history(name: str, *past: tuple[str, str, str]) -> Page:
    rows = "".join(
        f"<tr><td>{_button(number, 'Routine Inspection')}</td><td>{day}</td><td>{result}</td></tr>"
        for number, day, result in past
    )
    table = f"<table id='MainContent_tblInspection'><tr><th>Type</th></tr>{rows}</table>"
    return _page(_heading(name) + (table if past else f"<p>{NONE_HELD}</p>"))


def _item(title: str, seen: str, repeat: str = "No") -> str:
    said = (
        f"Observation: {seen}<br>Corrective action: Fix it.<br>Code reference: WFC 1-101<br>Chemical<br>"
        f"Action taken notes: Told the cook, a@b.com.<br>Repeat Violation: {repeat}<br>Corrected Onsite: No"
    )
    return f"<tr><td class='ViolationColumn'>{title}</td></tr><tr><td class='FullColumn'>{said}</td></tr>"


def _violations(name: str, day: str, priority: int, everything: int, *items: str, chosen: str = "0") -> Page:
    labels = (
        f"<label>Show Priority (CDC Risk Factor) Violations - {priority}</label>"
        f"<input id='MainContent_rblCDC_1' type='radio' name='{CONTENT}rblCDC' value='all'/>"
        f"<label>Show All Violations - {everything}</label>"
    )
    table = f"<table id='MainContent_tblViolation'><tr><th>Violation</th></tr>{''.join(items)}</table>"
    title = f"<span id='MainContent_lblInspection'>Routine Inspection on {day}</span>"
    return _page(
        f"{_heading(name)}{title}<span id='MainContent_rblCDC'>{labels}</span>{table if items else ''}{chosen}"
    )


HOT, FLOOR = _item("HOT HOLDING", "Soup at 90F.", repeat="Yes"), _item("FLOOR", "Dirty.")
PLACES = _listing(("LIC-1", "TEST CAFE", "Primarily Restaurant"), ("LIC-2", "TEST POOL", "Swimming Pool"))
HISTORY = _history(
    "TEST CAFE",
    ("12", "3/2/2026", "Reinspection Required"),
    ("11", "2/1/2026", "No Reinspection Required"),
    ("10", "12/1/2025", "No Reinspection Required"),
)


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day."""
    monkeypatch.setattr(madison, "today_utc", lambda: datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC))
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(madison, "PAUSE_SECONDS", 0)
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _site(monkeypatch: pytest.MonkeyPatch, reply: Callable[[str], Page]) -> list[str]:
    """Answer every button with reply(button), and the first visit with the search box; returns the buttons."""
    pressed: list[str] = []

    def send(_session: object, _url: str, form: bytes | None) -> Page:
        if form is None:
            return _page("<input id='MainContent_txtSearchEstablishment'/>")
        filled: Form = {name: values[0] for name, values in parse_qs(form.decode()).items()}
        button = filled.get("__EVENTTARGET", "Search").removeprefix(CONTENT)
        pressed.append(button)
        return reply(button)

    monkeypatch.setattr(forms.Session, "_send", send)
    return pressed


def _replies(**changed: Page) -> Callable[[str], Page]:
    pages = {
        "Search": PLACES,
        "LIC-1": HISTORY,
        "12": _violations("TEST CAFE", "3/2/2026", 1, 2, HOT),
        "rblCDC$1": _violations("TEST CAFE", "3/2/2026", 1, 2, FLOOR, HOT, chosen="1"),
        "11": _violations("TEST CAFE", "2/1/2026", 0, 0),
    }
    named = {"all_items": "rblCDC$1", "first": "12", "place": "LIC-1", "search": "Search"}
    pages |= {named[name]: page for name, page in changed.items()}
    return pages.__getitem__


def test_food_places_and_inspections_since(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pools are dropped, old inspections stay closed, and all violations are read when some aren't priority."""
    pressed = _site(monkeypatch, _replies())
    madison.fetch(saver, SINCE)
    assert pressed == ["Search", "LIC-1", "12", "rblCDC$1", "11"]
    cited, clean = sorted(madison.read(saver.folder), key=lambda visit: visit.date, reverse=True)
    assert (cited.id, cited.place_id, cited.result, cited.link) == ("12", "LIC-1", "Reinspection Required", madison.URL)
    assert (cited.address, cited.city, cited.zip) == ("1 MAIN ST", "MADISON", "53703")
    assert [(f.text, f.code, f.serious) for f in cited.findings] == [
        ("FLOOR", "WFC 1-101", False),
        ("HOT HOLDING", "WFC 1-101", True),
    ]
    assert cited.findings[1].note == "Soup at 90F. Action taken: Told the cook, [email removed]. Repeat violation."
    assert (clean.result, clean.findings) == ("No Reinspection Required", ())


def test_only_priority_needs_one_page(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """When every violation is a priority one, the page shown first is enough."""
    pressed = _site(monkeypatch, _replies(first=_violations("TEST CAFE", "3/2/2026", 1, 1, HOT)))
    madison.fetch(saver, SINCE)
    assert "rblCDC$1" not in pressed
    assert [f.serious for v in madison.read(saver.folder) for f in v.findings] == [True]


def test_suspended_license_is_closed(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The department says a place whose license is suspended must stop operating at once."""
    _site(monkeypatch, _replies(place=_history("TEST CAFE", ("12", "3/2/2026", "Immediate Suspension"))))
    madison.fetch(saver, SINCE)
    [visit] = madison.read(saver.folder)
    assert meaning(madison.STATUSES, visit.result) == CLOSED


@pytest.mark.parametrize("typed", ["Observations:", "observation :", ""], ids=["plural", "spaced", "missing"])
def test_observation_labelled_another_way(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, typed: str) -> None:
    """Inspectors type the labels, so what was seen is read however it is introduced."""
    item = HOT.replace("Observation:", typed)
    _site(monkeypatch, _replies(first=_violations("TEST CAFE", "3/2/2026", 1, 1, item)))
    madison.fetch(saver, SINCE)
    [note] = [finding.note for visit in madison.read(saver.folder) for finding in visit.findings]
    assert note == "Soup at 90F. Action taken: Told the cook, [email removed]. Repeat violation."


def test_name_punctuated_differently(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list says "TEST CAFE 7" and the place's own page "TEST CAFE #7"; both are the same place."""
    listing = _listing(("LIC-1", "TEST CAFE 7", "Primarily Restaurant"))
    _site(monkeypatch, _replies(search=listing, place=_history("TEST CAFE #7")))
    madison.fetch(saver, SINCE)
    assert not list(madison.read(saver.folder))


def test_place_without_name_or_inspections(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A licence with no name and no inspections gives no visit."""
    listing = _listing(("LIC-1", "", "Retail Food Establishment"))
    _site(monkeypatch, _replies(search=listing, place=_history("")))
    madison.fetch(saver, SINCE)
    assert not list(madison.read(saver.folder))


def test_later_fetch_never_reopens_inspections(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Another day asks for the places again and for no inspection already saved."""
    _site(monkeypatch, _replies())
    madison.fetch(saver, SINCE)
    collect.finish(saver, tmp_path / "agency")
    monkeypatch.setattr(madison, "today_utc", lambda: datetime(2026, 3, 21, tzinfo=UTC))
    pressed = _site(monkeypatch, _replies())
    madison.fetch(collect.start(tmp_path / "agency", "archiver/1", 1, 0), SINCE)
    assert pressed == ["Search", "LIC-1"]


@pytest.mark.parametrize(
    "pages",
    [
        {"first": _violations("TEST CAFE", "3/2/2026", 2, 2, HOT)},
        {"all_items": _violations("TEST CAFE", "3/2/2026", 1, 2, HOT)},
    ],
)
def test_count_that_does_not_match(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, pages: dict[str, Page]
) -> None:
    """Fewer rows than the page counts stops the fetch."""
    _site(monkeypatch, _replies(**pages))
    with pytest.raises(SourceError, match="the site says 2"):
        madison.fetch(saver, SINCE)


def test_priority_missing_from_full_list(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A full list without one of the priority violations is not trusted."""
    wrong = _violations("TEST CAFE", "3/2/2026", 1, 2, FLOOR, FLOOR)
    _site(monkeypatch, _replies(all_items=wrong))
    with pytest.raises(SourceError, match="missing from the full list"):
        madison.fetch(saver, SINCE)


@pytest.mark.parametrize(
    "pages",
    [
        {"place": _history("OTHER CAFE")},
        {"first": _violations("TEST CAFE", "3/9/2026", 0, 0)},
        {"first": _page("an unexpected error has occurred")},
    ],
)
def test_wrong_page(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, pages: dict[str, Page]) -> None:
    """Another place, another day or the site's error page is refused."""
    _site(monkeypatch, _replies(**pages))
    with pytest.raises(WrongPageError):
        madison.fetch(saver, SINCE)


@pytest.mark.parametrize(
    ("pages", "expected"),
    [
        ({"search": _listing()}, "list of every place is empty"),
        ({"place": _page(_heading("TEST CAFE"))}, "no table of inspections"),
    ],
)
def test_missing_part_stops(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, pages: dict[str, Page], expected: str
) -> None:
    """An empty list of all places, or a place page without its inspections, stops the fetch."""
    _site(monkeypatch, _replies(**pages))
    with pytest.raises(SourceError, match=expected):
        madison.fetch(saver, SINCE)
