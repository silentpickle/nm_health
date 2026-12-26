# Copyright (c) 2026 nm_health contributors
"""Philadelphia, Camden and Fargo: searching by day, reading place pages and Fargo's report form."""

import gzip
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from nm_health.agencies import collect, forms, philadelphia_form
from nm_health.agencies import tyler_facilities as tyler
from nm_health.agencies.forms import Page, WrongPageError

DAY = date(2026, 3, 2)
ON = "03/02/2026"
EARLIER = "01/05/2025"
ADDRESS = "1 MAIN  ST   <br>TESTTOWN, NJ 08000"
PHONE = "215-555-0100"
SMALL_LIMIT = 2
Reply = Callable[[str, dict[str, str]], str]


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day, without waiting."""
    monkeypatch.setattr(tyler, "today_utc", lambda: datetime(DAY.year, DAY.month, DAY.day, tzinfo=UTC))
    monkeypatch.setattr(tyler, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _serve(monkeypatch: pytest.MonkeyPatch, reply: Reply) -> list[str]:
    """Answer every address with reply(path, query); returns the addresses asked for."""
    asked: list[str] = []

    def send(_session: object, url: str, _form: bytes | None) -> Page:
        asked.append(url)
        parts = urlsplit(url)
        query = {name: values[0] for name, values in parse_qs(parts.query).items()}
        return Page(url, f"<html><body>{reply(parts.path.rpartition('/')[2], query)}</body></html>".encode())

    monkeypatch.setattr(forms.Session, "_send", send)
    return asked


def _listed(key: str, number: str, name: str, kind: str = "Food") -> str:
    permit = f"<div><b>Permit Type:</b> {kind}</div>" if kind else ""
    link = f"estab.cfm?{key}={number}&amp;inspectionID=9{number}"
    return (
        f"<a href='estab.cfm?{key}={number}'><b>{name}</b></a>{permit}"
        f"<div>{ADDRESS}<div>Last Inspection Date: <a href='{link}'>{ON}</a></div></div>"
    )


def _results(*entries: str, total: int, start: int = 1) -> str:
    shown = f"Displaying results {start} \u2013 {start + len(entries) - 1} of {total}" if total else ""
    return f"<b>{total} Facilities matched </b><br>{shown}<hr>{''.join(entries)}"


def _box(name: str, dated: str, about: str = "", content: str = "", footer: str = "") -> str:
    return (
        f"<div><div><b>{name}</b></div><div>{ADDRESS}{about}</div>"
        f"<div style='padding:5px;'>{dated}<br>{content}</div>{footer}</div>"
    )


def _place(name: str, *boxes: str) -> str:
    return f"<b style='font-size:14px;'>{name}</b><hr>{''.join(boxes)}"


def _violation(item: str, note: str) -> str:
    return (
        f"<b>{item}</b>. Surfaces clean<div><b>Violation Code:</b><i>8:24-1.1 Keep them clean.</i><br>"
        f"<img src='x.gif'> <b>Violation</b> {note}<div><div><b>8:24-1.1 Description:</b><br>Keep them clean."
        "</div></div><br></div><br>"
    )


def _camden_box(name: str, day: str, number: int, rating: str, cited: str = "") -> str:
    about = f"<div><b>Permit Type:</b> Food<br><b>Inspection Rating:</b> {rating}</div>"
    link = f"<a href='../_templates/1/Food/_report_full.cfm?domainID=1&amp;inspectionID={number}'>View</a><hr>"
    comments = f"<strong>Comments:<br></strong>Ask for the owner at {PHONE}."
    return _box(name, f"<b>Date:</b> {day}", about, link + cited + comments)


def _camden_site(file: str, query: dict[str, str]) -> str:
    """Three places over two pages, one of them not food."""
    if file == "search.cfm":
        if query.get("start") == "3":
            return _results(_listed("permitID", "3", "TEST DINER"), total=3, start=3)
        tattoo = _listed("permitID", "2", "TEST TATTOO", "Body Art/Tattoo")
        return _results(_listed("permitID", "1", "TEST CAFE"), tattoo, total=3)
    if query["permitID"] == "3":
        return _place("TEST DINER", _camden_box("TEST DINER", ON, 93, "Satisfactory"))
    twice = _violation("9", f"Old milk, call {PHONE}.") * 2
    bad = _camden_box("TEST CAFE", ON, 91, "Unsatisfactory", twice + _violation("51", "Grease."))
    return _place("TEST CAFE", _camden_box("TEST CAFE", EARLIER, 80, ""), bad)


def _saved_text(folder: Path) -> str:
    return "".join(gzip.decompress(path.read_bytes()).decode() for path in folder.glob("*.gz"))


def test_pages_food_places_and_violations(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """All pages are read, only food places opened, repeats dropped and no phone number saved."""
    asked = _serve(monkeypatch, _camden_site)
    tyler.CAMDEN.fetch(saver, DAY)
    assert [url.rpartition("?")[2] for url in asked if "estab" in url] == [
        "permitID=1&inspectionID=91",
        "permitID=3&inspectionID=93",
    ]
    earlier, bad, clean = tyler.CAMDEN.read(saver.folder)
    assert (earlier.id, earlier.date, earlier.result, earlier.findings) == ("80", "2025-01-05", tyler.NO_RESULT, ())
    assert (bad.result, bad.place_id, bad.address, bad.city, bad.zip) == (
        "Unsatisfactory",
        "1",
        "1 MAIN ST",
        "TESTTOWN",
        "08000",
    )
    assert [(f.code, f.text, f.note.split(",")[0]) for f in bad.findings] == [
        ("8:24-1.1", "Surfaces clean", "Old milk"),
        ("8:24-1.1", "Surfaces clean", "Grease."),
    ]
    assert (clean.name, clean.result, clean.findings) == ("TEST DINER", "Satisfactory", ())
    assert clean.link.endswith("estab.cfm?permitID=3&inspectionID=93")
    assert PHONE not in _saved_text(saver.folder)


@pytest.mark.parametrize(("shown", "accepted"), [(91, True), (92, False)], ids=["same inspection", "another"])
def test_place_under_another_name(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, shown: int, *, accepted: bool
) -> None:
    """A page under another name is the place listed only when it holds the inspection listed."""

    def reply(file: str, _query: dict[str, str]) -> str:
        if file == "search.cfm":
            return _results(_listed("permitID", "1", "TEST CAFE"), total=1)
        return _place("TEST DAY CARE", _camden_box("TEST DAY CARE", ON, shown, "Satisfactory"))

    _serve(monkeypatch, reply)
    if not accepted:
        with pytest.raises(WrongPageError, match="was shown"):
            tyler.CAMDEN.fetch(saver, DAY)
        return
    tyler.CAMDEN.fetch(saver, DAY)
    assert [visit.name for visit in tyler.CAMDEN.read(saver.folder)] == ["TEST DAY CARE"]


def test_nothing_found(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A day without inspections is a normal answer."""
    _serve(monkeypatch, lambda _file, _query: _results(total=0))
    tyler.CAMDEN.fetch(saver, DAY)
    assert list(tyler.CAMDEN.read(saver.folder)) == []


def test_repeated_place_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place listed twice means another was left out."""
    cafe = _listed("permitID", "1", "TEST CAFE")
    _serve(monkeypatch, lambda _file, _query: _results(cafe, cafe, total=2))
    with pytest.raises(collect.SourceError, match="got 1 rows and the site says 2"):
        tyler.CAMDEN.fetch(saver, DAY)


def test_page_that_did_not_turn_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first page again isn't the second."""
    _serve(monkeypatch, lambda _file, _query: _results(_listed("permitID", "1", "TEST CAFE"), total=2))
    with pytest.raises(WrongPageError, match="places from 2"):
        tyler.CAMDEN.fetch(saver, DAY)


def test_page_behind_the_search_kept(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place's page may not show the inspection the search found yet: what it shows is kept, to be asked again."""
    listed = _results(_listed("permitID", "1", "TEST CAFE"), total=1)
    shown = _place("TEST CAFE", _camden_box("TEST CAFE", EARLIER, 80, "Satisfactory"))
    _serve(monkeypatch, lambda file, _query: listed if file == "search.cfm" else shown)
    tyler.CAMDEN.fetch(saver, DAY)
    assert [visit.id for visit in tyler.CAMDEN.read(saver.folder)] == ["80"]
    assert list(saver.folder.glob("place-1-*-not-yet-*"))


def test_wrong_place_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Another place's page is never taken."""
    shown = _place("OTHER CAFE")
    listed = _results(_listed("permitID", "1", "TEST CAFE"), total=1)
    _serve(monkeypatch, lambda file, _query: listed if file == "search.cfm" else shown)
    with pytest.raises(WrongPageError):
        tyler.CAMDEN.fetch(saver, DAY)


def test_item_without_details_kept(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An item cited with an empty box where its rule belongs is listed by its own words."""
    listed = _results(_listed("permitID", "1", "TEST CAFE"), total=1)
    cited = "<b>17</b>. Cold holding<div> </div><br>" + _violation("51", "Grease.")
    shown = _place("TEST CAFE", _camden_box("TEST CAFE", ON, 91, "Satisfactory", cited))
    _serve(monkeypatch, lambda file, _query: listed if file == "search.cfm" else shown)
    tyler.CAMDEN.fetch(saver, DAY)
    [visit] = tyler.CAMDEN.read(saver.folder)
    assert [(f.code, f.text, f.note) for f in visit.findings] == [
        ("17", "Cold holding", ""),
        ("8:24-1.1", "Surfaces clean", "Grease."),
    ]


@pytest.mark.parametrize(
    ("cited", "texts"), [("<b>9</b>. Food Protection.<br>", ["Food Protection."]), ("<b>9</b>. <br>", None)]
)
def test_item_without_a_box(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, cited: str, texts: list[str] | None
) -> None:
    """An item with nothing written under it is still shown; one without even its text can't pass for a clean visit."""
    listed = _results(_listed("permitID", "1", "TEST CAFE"), total=1)
    shown = _place("TEST CAFE", _camden_box("TEST CAFE", ON, 91, "Unsatisfactory", cited))
    _serve(monkeypatch, lambda file, _query: listed if file == "search.cfm" else shown)
    if texts is None:
        with pytest.raises(collect.SourceError, match="1 items cited, 0 with"):
            tyler.CAMDEN.fetch(saver, DAY)
        return
    tyler.CAMDEN.fetch(saver, DAY)
    [visit] = tyler.CAMDEN.read(saver.folder)
    assert [(finding.code, finding.text, finding.note) for finding in visit.findings] == [("9", texts[0], "")]


def _philadelphia_box(number: int, template: str, *notes: str) -> str:
    items = "".join(f"<div style='background-color:#EFEFEF;padding:5px;'>{note}</div>" for note in notes)
    link = f"../_templates/1/{template}/_report_full.cfm?inspectionID={number}&amp;userID=0"
    footer = f"{items}<div><a href='{link}'>View Full Inspection Report</a></div>"
    return _box("TEST CAFE", f"<b>Inspection Date:</b> {ON if number else ''}", footer=footer)


def _philadelphia_site(types: dict[str, list[str]]) -> Reply:
    """A search that shows only the limit's worth of places for "Any", and all of one facility type."""

    def reply(file: str, query: dict[str, str]) -> str:
        if file == "search.cfm":
            found = types.get(query["facType"], ["1", "2"])
            entries = [_listed("facilityID", number, f"CAFE {number}", "") for number in found]
            return _results(*entries, total=len(found))
        if file == "estab.cfm":
            number = query["facilityID"]
            box = _philadelphia_box(
                int(number),
                "RetailFood",
                "26 Loose bait.",
                "45 Dirty machine.",
                "55 Odd.",
                "74 Other.",
                "No number here.",
            )
            return _place(f"CAFE {number}", box, _philadelphia_box(0, "EE", ""))
        options = "".join(f"<option value='{kind}'>x</option>" for kind in ["Any", *types])
        return f"<select name='facType'>{options}</select>"

    return reply


SMALL = replace(tyler.PHILADELPHIA, most=SMALL_LIMIT)


def test_full_day_split_by_type(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A day at the search's limit is asked by facility type; child care reports are left out."""
    _serve(monkeypatch, _philadelphia_site({"1": ["1"], "2": ["2"], "9": ["3"]}))
    SMALL.fetch(saver, DAY)
    visits = list(SMALL.read(saver.folder))
    assert [visit.place_id for visit in visits] == ["1", "2", "3"]
    assert [(f.code, f.text, f.note, f.serious) for f in visits[0].findings] == [
        ("26", "Toxic substances properly identified, stored & used", "Loose bait.", True),
        ("45", philadelphia_form.ITEMS["45"], "Dirty machine.", False),
        ("55", "Item 55", "Odd.", False),
        ("74", "Philadelphia Ordinances", "Other.", False),
        ("", "Note", "No number here.", False),
    ]
    assert "userID" not in _saved_text(saver.folder)


@pytest.mark.parametrize(
    ("types", "message"),
    [({"1": ["1", "2"]}, "alone reaches"), ({"1": ["1"]}, "types hold 1 places")],
    ids=["type_full", "types_short"],
)
def test_unsplittable_day_stops(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, types: dict[str, list[str]], message: str
) -> None:
    """Places the limit may hide are never skipped silently."""
    _serve(monkeypatch, _philadelphia_site(types))
    with pytest.raises(collect.SourceError, match=message):
        SMALL.fetch(saver, DAY)


def test_cart_owner_is_never_saved(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner's name in a listing is dropped before anything is kept, and the cart's page is still recognised."""
    listed = "DOE, JANE/TEST CART/V05104"
    found = _results(_listed("facilityID", "1", listed, ""), total=1)
    box = _philadelphia_box(1, "RetailFood", "45 Dirty machine.").replace("TEST CAFE", listed)
    _serve(monkeypatch, lambda file, _query: found if file == "search.cfm" else _place(listed, box))
    tyler.PHILADELPHIA.fetch(saver, DAY)
    [visit] = tyler.PHILADELPHIA.read(saver.folder)
    assert visit.name == "TEST CART / V05104"
    assert "DOE" not in _saved_text(saver.folder)


def test_unknown_report_kind_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only food and child care reports are known."""
    listed = _results(_listed("facilityID", "1", "TEST CAFE", ""), total=1)
    shown = _place("TEST CAFE", _philadelphia_box(1, "Pool"))
    _serve(monkeypatch, lambda file, _query: listed if file == "search.cfm" else shown)
    with pytest.raises(collect.SourceError, match="unknown kind"):
        tyler.PHILADELPHIA.fetch(saver, DAY)


def _fargo_box(day: str, number: int) -> str:
    link = f"https://example.test/_paper_form.cfm?inspectionID={number}&amp;wguid=5&amp;wgunm=sysact"
    content = f"<b>Inspection Type:</b> Routine<br><a href='{link}'>View Full Report</a>"
    return _box("TEST CAFE", f"<b>Date:</b> {day}", "<div><b>Permit Type:</b> Food</div>", content)


def _cell(label: str, value: str = "") -> str:
    return f"<td><strong>{label}</strong><br>{value}</td>"


def _choice(word: str, circled: str) -> str:
    style = "padding:3px;border:solid 1.5px red" if word == circled else "padding:3px"
    return f"<td><span style='{style}'>{word}</span></td>"


def _report(circled: str, counted: int, observed: str = "", day: str = ON) -> str:
    """The inspection form: item 22 as circled, item 49 marked out, and the observations."""
    choices = "".join(_choice(word, circled) for word in ("IN", "OUT", "N/A", "N/O"))
    checklist = (
        f"<table><tr><td>22</td>{choices}<td>Cold holding</td><td></td><td></td></tr>"
        "<tr><td>49</td><td>X</td><td>Surfaces clean</td><td></td><td></td></tr></table>"
    )
    head = (
        f"<table><tr>{_cell('Establishment', 'TEST CAFE')}{_cell('Telephone #', PHONE)}</tr><tr>"
        f"{_cell('No. of Risk Factor/Intervention Violations')}<td>{counted}</td>{_cell('Date')}<td>{day}</td></tr>"
        "</table>"
    )
    title = "<table><tr><td><h3>OBSERVATIONS AND CORRECTIVE ACTIONS</h3></td></tr></table>"
    return f"{head}{checklist}{title}<table>{observed}</table>"


def _observed(item: str) -> str:
    return f"<tr><td>{item}</td><td>3-501.16</td><td>Warm cooler, call {PHONE}.</td><td></td></tr>"


def _fargo_site(reports: dict[str, str]) -> Reply:
    boxes = [_fargo_box(ON, 91), _fargo_box("02/01/2026", 90), _fargo_box(EARLIER, 80)]

    def reply(file: str, query: dict[str, str]) -> str:
        if file == "search.cfm":
            pool = _listed("permitID", "2", "TEST POOL", "Pool")
            return _results(_listed("permitID", "1", "TEST CAFE"), pool, total=2)
        if file == "estab.cfm":
            return _place("TEST CAFE", *boxes)
        return reports[query["inspectionID"]]

    return reply


SINCE = date(2026, 3, 1)
REPORTS = {"91": _report("OUT", 1, _observed("22")), "90": _report("IN", 0, day="02/01/2026")}


def test_reports_read_and_sign_in_not_saved(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Circled OUT and marked items are findings; older inspections have no report and aren't shown."""
    _serve(monkeypatch, _fargo_site(REPORTS))
    tyler.FARGO.fetch(saver, SINCE)
    [visit] = tyler.FARGO.read(saver.folder)
    assert (visit.id, visit.kind, visit.result) == ("91", "Routine", tyler.NO_RESULT)
    assert [(f.code, f.text, f.serious) for f in visit.findings] == [
        ("3-501.16", "Cold holding", True),
        ("49", "Surfaces clean", False),
    ]
    assert visit.findings[0].note.startswith("Warm cooler")
    everything = _saved_text(saver.folder) + str(saver.files)
    assert not any(private in everything for private in ("wguid", "sysact", PHONE))


@pytest.mark.parametrize(
    ("offered", "stops"), [("", False), ("<a href='x_paper_y?inspectionID='>View Full Report</a>", True)]
)
def test_inspection_with_no_report_offered(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, offered: str, *, stops: bool
) -> None:
    """Seen live: a stall's check before opening has no report, and is left out; a report without a number stops."""
    content = f"<b>Inspection Type:</b> Preoperational<br>{offered}"
    bare = _box("TEST CAFE", f"<b>Date:</b> {ON}", "<div><b>Permit Type:</b> Temporary Food</div>", content)
    site = _fargo_site({})
    _serve(monkeypatch, lambda file, query: _place("TEST CAFE", bare) if file == "estab.cfm" else site(file, query))
    with pytest.raises(collect.SourceError, match="without its report's number") if stops else nullcontext():
        tyler.FARGO.fetch(saver, SINCE)
    assert not list(tyler.FARGO.read(saver.folder))


def test_second_fetch_asks_no_page_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place not inspected since is copied from the last fetch, reports and all."""
    asked = _serve(monkeypatch, _fargo_site(REPORTS))
    tyler.FARGO.fetch(saver, SINCE)
    collect.finish(saver, saver.folder.with_name("agency"))
    again = collect.start(saver.folder.with_name("agency"), "archiver/1", 1, 0)
    asked.clear()
    tyler.FARGO.fetch(again, SINCE)
    assert not [url for url in asked if "estab" in url or "_paper" in url]
    assert [visit.id for visit in tyler.FARGO.read(again.folder)] == ["91"]


@pytest.mark.parametrize(
    ("report", "error"),
    [
        (_report("OUT", 0), collect.SourceError),
        (_report("IN", 0, _observed("7")), collect.SourceError),
        (_report("IN", 0, day=EARLIER), WrongPageError),
    ],
    ids=["count_differs", "unknown_item", "wrong_day"],
)
def test_bad_report_stops(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, report: str, error: type[Exception]
) -> None:
    """A report we can't read in full, or for another inspection, stops the fetch."""
    _serve(monkeypatch, _fargo_site({"91": report}))
    with pytest.raises(error):
        tyler.FARGO.fetch(saver, SINCE)


@pytest.mark.parametrize(
    ("listed", "shown"),
    [
        ("Doe, Jane/Test Cart/V05104", "Test Cart / V05104"),
        ("Jane Doe / Test Cart / V00051 / Roamer", "Test Cart / V00051 / Roamer"),
        ("V00780/Doe, Jane/Test Cart", "V00780 / Test Cart"),
        ("Jane Doe/Test Truck, #03247", "Test Truck, #03247"),
        ("Doe, Jane/Fruit Truck, V03233", "Fruit Truck, V03233"),
        ("Doe, Jane/Test Kitchen", "Test Kitchen"),
        ("Doe, Jane & Jo / Test Cart / V000839", "Test Cart / V000839"),
        ("Doe,Jane,Jo/Test Fudge/Permanent Vendor", "Test Fudge / Permanent Vendor"),
        ("Jane Doe / Test Food Cart/00849", "Test Food Cart / 00849"),
        ("Test Cart/ V03224/Doe,Jane", "Test Cart / V03224"),
        ("Doe,Jane/V05482", "Food cart V05482"),
        ("Doe, Jane Lunch Cart #V00818", "Food cart #V00818"),
        ("Test-Mart, #60135", "Test-Mart, #60135"),
        ("V05482", "V05482"),
        ("Test Partners / Soup, Salad, Bread / Vendor", "Test Partners / Soup, Salad, Bread / Vendor"),
        ("Test School, East Campus", "Test School, East Campus"),
        ("Test Cart/ V08197", "Test Cart/ V08197"),
        ("Test Deli, Inc.", "Test Deli, Inc."),
        ("Test Deli, Inc/Kitchen", "Test Deli, Inc/Kitchen"),
        ("Test Cafe/Bakery", "Test Cafe/Bakery"),
    ],
)
def test_cart_is_shown_without_its_owner(listed: str, shown: str) -> None:
    """Philadelphia puts an owner's name before a food cart's; a business with a slash or comma keeps its name."""
    assert tyler.without_owner(listed) == shown
