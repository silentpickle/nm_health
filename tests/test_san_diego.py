# Copyright (c) 2026 nm_health contributors
"""San Diego County: the search that lists every place with its inspections."""

import gzip
import json
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, san_diego, store
from nm_health.agencies.collect import Row, SourceError
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.record import Visit
from tests.agency_samples import saved_sample

TODAY, SINCE = date(2026, 3, 20), date(2026, 1, 1)
RECENT, EARLIER, OLD = "2026-03-02", "2026-02-01", "2025-12-31"
CITED = 2
Sizes = list[tuple[int, int]]  # the page size and number of each question
Answer = Callable[[int, int], object]  # what the search says to a page size and number


def _violation(cited: str, major: str = "N") -> Row:
    return {"violation": "Short name", "violation_accela": cited, "major_violation": major, "link": "http://x"}


def _inspection(number: str, day: str = RECENT, **changed: object) -> Row:
    said = {"inspection_id": number, "type": "Routine", "score": "95", "grade": "A", "completed_date": day}
    return {**said, "status": "Complete", "violations": [], **changed}


def _place(number: str, *inspections: Row, kind: str = "Restaurant Food Facility") -> Row:
    said = {"business_id": number, "name": "TEST  CAFE", "business_type": kind, "city": "SAN DIEGO", "zip": "92101"}
    where = {"address": "1 MAIN ST, STE 2, SAN DIEGO, CA 92101", "lat": "32.7", "long": "-117.1"}
    return {**said, **where, "phone": "(619) 555-0100", "inspections": list(inspections)}


def _result(total: int, *places: Row) -> Row:
    return {"result": list(places), "soundex": False, "total_count": total}


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fixed day, and no waiting."""
    monkeypatch.setattr(san_diego, "today_utc", lambda: datetime.combine(TODAY, datetime.min.time(), UTC))
    monkeypatch.setattr(time, "sleep", lambda _: None)


def _site(monkeypatch: pytest.MonkeyPatch, answer: Answer) -> Sizes:
    asked: Sizes = []

    def send(self: forms.Session[Page], url: str, form: bytes | None) -> Page:
        assert form is not None
        sent = parse_qs(form.decode())
        size, number = int(sent["page_count"][0]), int(sent["page_number"][0])
        asked.append((size, number))
        said = answer(size, number)
        return self.shown(url, said if isinstance(said, bytes) else json.dumps(said).encode())

    monkeypatch.setattr(forms.Session, "_send", send)
    return asked


def _fetched(tmp_path: Path) -> list[Visit]:
    folder = tmp_path / "agency"
    saver = collect.start(folder, "test", 1, 0)
    san_diego.fetch(saver, SINCE)
    collect.finish(saver, folder)
    return list(san_diego.read(folder))


def test_places_across_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every page the count calls for is asked, and each inspection is read."""
    size = san_diego.PAGE_SIZES[0]
    monkeypatch.setattr(san_diego, "PAGE_SIZES", (1, size))
    places = [_place("1", _inspection("11")), _place("2", _inspection("21"))]
    asked = _site(monkeypatch, lambda _size, number: _result(len(places), places[number - 1]))
    visits = _fetched(tmp_path)
    assert asked == [(1, 1), (1, 2)]
    assert [(v.id, v.place_id) for v in visits] == [("11", "1"), ("21", "2")]
    first = visits[0]
    assert (first.name, first.address, first.city) == ("TEST CAFE", "1 MAIN ST, STE 2", "San Diego")
    assert first.link.endswith("restaurant_detail.htm?business_id=1")


def test_missed_place_asked_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place repeated in one walk and another dropped is found with the next page size."""
    one, two = _place("1", _inspection("11")), _place("2", _inspection("21"))
    first, second = san_diego.PAGE_SIZES[:2]
    asked = _site(monkeypatch, lambda size, _number: _result(2, one, two if size == second else one))
    assert [v.id for v in _fetched(tmp_path)] == ["11", "21"]
    assert asked == [(first, 1), (second, 1)]


def test_count_never_met(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fewer different places than the site counts, at every page size, stops the fetch."""
    _site(monkeypatch, lambda _size, _number: _result(2, _place("1", _inspection("11"))))
    with pytest.raises(SourceError, match="found 1 different places and the site says 2"):
        _fetched(tmp_path)


def test_nothing_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty list is an answer."""
    _site(monkeypatch, lambda _size, _number: _result(0))
    assert _fetched(tmp_path) == []


@pytest.mark.parametrize(
    ("said", "error"), [(b"<html>busy</html>", WrongPageError), ({"result": []}, SourceError)], ids=["html", "no_count"]
)
def test_wrong_answer(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, said: object, error: type[Exception]) -> None:
    """A page that isn't the list, or lacks its count, is never read as empty."""
    _site(monkeypatch, lambda _size, _number: said)
    with pytest.raises(error):
        _fetched(tmp_path)


def test_homes_and_phones_not_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A home's name and address, phone numbers and old inspections never reach the disk."""
    home = _place("2", _inspection("21"), kind="Class A Cottage Food Operation")
    kitchen = _place("3", _inspection("31"), kind="Microenterprise Home Kitchen")
    idle = _place("4", _inspection("41", OLD))
    cafe = _place("1", _inspection("11"), _inspection("10", OLD))
    _site(monkeypatch, lambda _size, _number: _result(4, cafe, home, kitchen, idle))
    assert [v.id for v in _fetched(tmp_path)] == ["11"]
    saved = b"".join(gzip.decompress(p.read_bytes()) for p in (tmp_path / "agency").glob("*.gz"))
    assert b"555-0100" not in saved
    assert saved.count(b"1 MAIN ST") == 1


def test_clean_and_cited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Violations keep their number, words and major flag; a zero score is no score."""
    cited = [_violation("7. Proper  holding\r\n temperatures", "Y"), _violation("No Valid Permit")]
    clean = _inspection("11", grade="", score="100")
    dirty = _inspection("12", grade="", score="0", violations=cited)
    _site(monkeypatch, lambda _size, _number: _result(1, _place("1", clean, dirty)))
    first, second = _fetched(tmp_path)
    assert (first.findings, first.result, first.score) == ((), "Complete", "100")
    assert second.score == ""
    assert len(second.findings) == CITED
    assert [(f.code, f.text, f.serious) for f in second.findings] == [
        ("7", "Proper holding temperatures", True),
        ("", "No Valid Permit", False),
    ]


def test_no_access_without_findings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An inspector who got no access and cited nothing made no inspection."""
    nothing = _inspection("11", status="No Access", grade="")
    cited = _inspection("12", status="No Access", grade="", violations=[_violation("No Valid Permit")])
    _site(monkeypatch, lambda _size, _number: _result(1, _place("1", nothing, cited)))
    assert [(v.id, v.result) for v in _fetched(tmp_path)] == [("12", "No Access")]


@pytest.mark.parametrize(
    ("words", "latest"),
    [
        (("Approved to Reopen", "Ordered Closed", "A"), "Approved to Reopen"),
        (("", "Ordered Closed"), "Ordered Closed"),
        (("Self Closed", "Ordered Closed"), "Ordered Closed"),
        (("A", "Self Closed"), "Self Closed"),
        (("", "A"), "A"),
    ],
    ids=["reopened_wins", "closing_over_unscored", "ordered_over_self", "self_over_grade", "grade_over_unscored"],
)
def test_same_day_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: tuple[str, ...], latest: str) -> None:
    """On one day the site shows the reopening, else the closing, else the grade."""
    rows = [
        _inspection(str(n), grade="A" if word == "A" else "", status="Complete" if word in ("A", "") else word)
        for n, word in enumerate(words)
    ]
    _site(monkeypatch, lambda _size, _number: _result(1, _place("1", *rows)))
    assert store.newest_first(san_diego.AGENCY, _fetched(tmp_path))[0].result == latest


def test_stopped_fetch_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page saved before the fetch stopped isn't asked for again."""
    monkeypatch.setattr(san_diego, "PAGE_SIZES", (1,))
    places = [_place("1", _inspection("11", EARLIER)), _place("2", _inspection("21"))]
    broken: list[object] = [b"", _result(2, places[1])]
    asked = _site(monkeypatch, lambda _size, number: _result(2, places[0]) if number == 1 else broken.pop(0))
    monkeypatch.setattr(collect, "RETRY_WAITS", ())
    with pytest.raises(WrongPageError):
        _fetched(tmp_path)
    assert [v.id for v in _fetched(tmp_path)] == ["11", "21"]
    assert asked == [(1, 1), (1, 2), (1, 2)]


def test_sample_closure_reopened(tmp_path: Path) -> None:
    """The real closure and its reopening read in order, and every word is listed."""
    visits = list(san_diego.read(saved_sample("san-diego-county", tmp_path)))
    shut = [v for v in store.newest_first(san_diego.AGENCY, visits) if v.name == "SAYA BRASSERIE CAFE"]
    assert [v.result for v in shut] == ["Approved to Reopen", "A", "Ordered Closed"]
    assert any(v.findings for v in visits)
    assert {v.result for v in visits} <= {"A", "B", "Complete", "Approved to Reopen", "Ordered Closed"}
