# Copyright (c) 2026 nm_health contributors
"""Monmouth County's town lists: three lines to a place, repeats taken once, and the county's own word kept."""

from datetime import date
from pathlib import Path

import pytest

from nm_health.agencies import collect, monmouth_county
from nm_health.agencies.forms import Page, Session, WrongPageError
from nm_health.agencies.record import Visit
from nm_health.statuses import Doors, State, meaning

SINCE = date(2026, 1, 1)
TOWNS = {"325": "Test Town", "332": "Other Town"}


def place(name: str, result: str, day: str, report: str | None = "41") -> str:
    """One place's three lines."""
    link = "" if report is None else f'<a href="SansReports/{report}/report.pdf">View Inspection Report</a>'
    return (
        f"<tr><td>&nbsp;</td><td><strong>{name} </strong></td><td>1 MAIN ST </td></tr>"
        f"<tr><td>&nbsp;</td><td>{result}</td><td>{day}</td></tr>"
        f"<tr><td class='InspBottomLine'>&nbsp;</td><td class='InspBottomLine'>{link}</td></tr>"
    )


def table(town: str, *places: str) -> str:
    """A town's table."""
    heading = f"<tr><td colspan='4'><strong>{town}</strong></td></tr>"
    return f"<table class='table'>{heading}{''.join(places)}</table>"


def page(chosen: str, below: str) -> bytes:
    """The search page with a town chosen."""
    options = "".join(
        f'<option value="{number}"{" selected" if number == chosen else ""}>{name} </option>'
        for number, name in TOWNS.items()
    )
    select = f'<select name="{monmouth_county.TOWN_FIELD}"><option value="0">All</option>{options}</select>'
    return f'<html><body><form><input type="hidden" name="__VIEWSTATE" value="x">{select}</form>{below}</body></html>'.encode()


NOTHING = "<p>No results found.</p>"


def fetched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, below: str, shown: str | None = None) -> collect.Saver:
    """Fetch the two towns: the first answers with `below`, the second with nothing."""

    def send(_session: object, url: str, form: bytes | None) -> Page:
        if form is None:
            return Page(url, page("0", ""))
        asked = "325" if b"MunicipalityID=325" in form else "332"
        return Page(url, page(shown or asked, below if asked == "325" else NOTHING))

    monkeypatch.setattr(Session, "_send", send)
    monkeypatch.setattr(monmouth_county, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", ())
    saver = collect.start(tmp_path / "agency", "test", 1, 0)
    monmouth_county.fetch(saver, SINCE)
    return saver


def read(saver: collect.Saver) -> list[Visit]:
    """The fetched visits."""
    return list(monmouth_county.read(saver.folder))


def test_places_read_from_the_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Name, address, town, the county's word, the date and the report's link."""
    [visit] = read(fetched(tmp_path, monkeypatch, table("Test Town", place("TEST CAFE", "Satisfactory", "1/30/2026"))))
    assert (visit.id, visit.name, visit.address, visit.city, visit.date, visit.result) == (
        "41",
        "TEST CAFE",
        "1 MAIN ST",
        "Test Town",
        "2026-01-30",
        "Satisfactory",
    )
    assert visit.link == f"{monmouth_county.BASE_URL}SansReports/41/report.pdf"


def test_old_places_and_repeats_left_out(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One visit per report, and none from before the window."""
    cafe = place("TEST CAFE", "Satisfactory", "1/30/2026")
    old = place("OLD CAFE", "Satisfactory", "12/31/2025", "42")
    assert [v.name for v in read(fetched(tmp_path, monkeypatch, table("Test Town", cafe, cafe, old)))] == ["TEST CAFE"]


@pytest.mark.parametrize(
    ("words", "shown"),
    [
        (("Incomplete", "Incomplete"), ["Incomplete"]),
        (("Incomplete", "Satisfactory"), ["Satisfactory"]),
        (("Satisfactory", "Unsatisfactory"), []),
    ],
    ids=["incomplete-alone", "incomplete-and-judged", "two-judgements"],
)
def test_report_listed_with_words(
    words: tuple[str, str], shown: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Incomplete yields to a judgement; two different judgements are not chosen between."""
    lines = table("Test Town", *(place("TEST CAFE", word, "1/30/2026") for word in words))
    assert [visit.result for visit in read(fetched(tmp_path, monkeypatch, lines))] == shown


def test_place_without_report_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A place with no report has no number to be known by."""
    lines = table("Test Town", place("TEST CAFE", "Satisfactory", "1/30/2026", None))
    assert not read(fetched(tmp_path, monkeypatch, lines))
    assert "TEST CAFE has no report number" in capsys.readouterr().err


@pytest.mark.parametrize(
    "broken",
    [
        "",
        table("Another Town", place("TEST CAFE", "Satisfactory", "1/30/2026")),
        table("Test Town", "<tr><td>stray</td></tr>"),
        table("Test Town", "<tr><td>a</td></tr>" * 3),
    ],
    ids=["no-table", "other-heading", "uneven-lines", "other-layout"],
)
def test_unexpected_list_stops(broken: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A list that isn't laid out as expected stops the fetch."""
    with pytest.raises(collect.SourceError):
        fetched(tmp_path, monkeypatch, broken)


def test_another_town_is_wrong(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page with another town chosen is not accepted."""
    with pytest.raises(WrongPageError):
        fetched(tmp_path, monkeypatch, NOTHING, shown="332")


def test_unsatisfactory_not_closed() -> None:
    """Asked to stop is not the same as closed; Incomplete has no grade."""
    assert meaning(monmouth_county.STATUSES, "Unsatisfactory").doors is Doors.UNKNOWN
    assert meaning(monmouth_county.STATUSES, "Incomplete").state is State.NO_GRADE
