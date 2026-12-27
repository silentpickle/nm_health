# Copyright (c) 2026 nm_health contributors
"""Tulsa: the day's list of places, each place's inspections, and each inspection's page."""

import base64
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, tulsa
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.tulsa import Page

DAY = date(2026, 3, 2)
EARLIER = date(2025, 3, 2)
MORE_THAN_A_PAGE = tulsa.PAGE_ROWS + 1
NONE_LISTED = f"<div id='searchResults'>{tulsa.NONE_LISTED}.</div>"
Form = dict[str, str]
Asked = dict[str, str]


def _link(action: str, **numbers: str) -> str:
    asked = "&".join([f"action={action}", *(f"{name}={value}" for name, value in numbers.items())])
    return f"facility.cfm?{base64.b64encode(asked.encode()).decode()}"


def _entry(place: str, name: str, kind: str = "Food Service", address: str = "1 MAIN ST \nTULSA, OK 74000 ") -> str:
    printed = f"{name}<br />{address}<br />" if address else f"{name}<br />"
    more = f"<a href='{_link('doViewAll', facilityID=place)}' class='resultMore'>View All</a>"
    return f"{printed}<span class='resultDate'>Establishment Type: {kind}</span> - {more}<br /><br />"


def _search(*entries: str, total: int | None = None, start: int = 1, day: date = DAY) -> str:
    total = len(entries) if total is None else total
    numbers = f"<strong>{start}</strong> - <strong>{start + len(entries) - 1}</strong> of <strong>{total}</strong>"
    echoed = f"<input type='hidden' name='startDate' value='{day:%m/%d/%Y} {tulsa.MIDNIGHT}' />"
    header = f"<div id='searchResultsHeader'>Results {numbers}</div>"
    return f"<form>{echoed}</form><div id='searchResults'>{header}{''.join(entries)}</div>"


def _history(place: str, *inspections: tuple[str, date]) -> str:
    items = "".join(
        f"<li><a href='{_link('doViewInspection', inspectionID=number, facilityID=place)}'>"
        f"Inspection Date: {day:%m/%d/%Y}</a><br />Inspection Purpose: Routine</li>"
        for number, day in inspections
    )
    return f"<div id='searchResults'><h3>TEST CAFE</h3><div id='inspectionHistory'><ul>{items}</ul></div></div>"


def _group(title: str, *items: tuple[str, str]) -> str:
    listed = "".join(
        f"<li value='{code}'><a href='x'>Rule {code}</a><br /><br /><strong>Inspector Comments</strong><br />"
        f"{note}<br /><br /></li>"
        for code, note in items
    )
    return f"<div id='violationTypes'><a>{title}</a></div><ol>{listed or '<i>No violations exist for this.</i>'}</ol>"


def _inspection(
    number: str,
    day: date = DAY,
    result: str = "Compliant",
    risk: Sequence[tuple[str, str]] = (),
    general: Sequence[tuple[str, str]] = (),
) -> str:
    facts = {"Inspection Date:": f"{day:%B %d, %Y}", "Inspection Purpose:": "Routine", "Inspection Result:": result}
    facts["Actions Taken:"] = "Follow-Up Notice Issued: Yes"
    rows = "".join(f"<tr><td>{label}</td><td>{value}</td></tr>" for label, value in facts.items())
    groups = _group("CDC Risk Factor Violations", *risk) + _group("Other Violations") + _group("General", *general)
    return (
        f"<div id='inspectionMenu'><a href='https://example.test/r.cfm?inspectionID={number}'>Form</a></div>"
        f"<div id='inspectionInfo'><table>{rows}</table></div><div id='inspectionViolations'>{groups}</div>"
        "<strong>Inspector Comments</strong>Ask PAT DOE at pat@example.com."
    )


def _page(content: str) -> Page:
    return Page(tulsa.SEARCH_URL, f"<html><body>{content}</body></html>".encode("cp1252"))


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day, without waits."""
    monkeypatch.setattr(tulsa, "today_utc", lambda: datetime(DAY.year, DAY.month, DAY.day, tzinfo=UTC))
    monkeypatch.setattr(tulsa, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _site(monkeypatch: pytest.MonkeyPatch, searches: Sequence[str], pages: dict[str, str]) -> list[Asked]:
    """Answer the searches in turn from `searches`, and each page by its number; returns what was asked."""
    sent: list[Asked] = []
    in_turn = iter(searches)

    def send(_session: object, url: str, form: bytes | None) -> Page:
        if form is None:
            asked = parse_qs(base64.b64decode(url.partition("?")[2]).decode())
            sent.append({name: values[0] for name, values in asked.items()})
            return _page(pages[asked.get("inspectionID", asked["facilityID"])[0]])
        filled = {name: values[0] for name, values in parse_qs(form.decode(), keep_blank_values=True).items()}
        sent.append(filled)
        return _page(next(in_turn, searches[-1]))

    monkeypatch.setattr(forms.Session, "_send", send)
    return sent


def _visit_pages() -> dict[str, str]:
    return {
        "7": _history("7", ("71", DAY), ("70", EARLIER)),
        "8": _history("8", ("81", DAY)),
        "71": _inspection("71", risk=[("9", "Ice \u2019bin\u2019 dirty. Call 918-555-0100.")], general=[("45", "A.")]),
        "81": _inspection("81", result=""),
    }


def test_inspections_since_the_date(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Violations and clean inspections are read; older ones aren't asked for, and nothing private is saved."""
    listed = _search(_entry("7", "TEST CAFE"), _entry("8", "TEST CART", address=""))
    sent = _site(monkeypatch, [listed], _visit_pages())
    tulsa.fetch(saver, DAY)
    assert [asked.get("inspectionID") for asked in sent[1:]] == [None, "71", None, "81"]
    cited, clean = sorted(tulsa.read(saver.folder), key=lambda visit: visit.id)
    assert (cited.id, cited.place_id, cited.name, cited.date) == ("71", "7", "TEST CAFE", "2026-03-02")
    assert (cited.address, cited.city, cited.zip, cited.result) == ("1 MAIN ST", "TULSA", "74000", "Compliant")
    assert cited.link == f"{tulsa.SITE}/{_link('doViewInspection', inspectionID='71', facilityID='7')}"
    assert [(f.code, f.text, f.serious) for f in cited.findings] == [("9", "Rule 9", True), ("45", "Rule 45", False)]
    assert cited.findings[0].note.startswith("Ice \u2019bin\u2019 dirty.")
    assert (clean.name, clean.address, clean.result, clean.findings) == ("TEST CART", "", tulsa.NO_RESULT, ())
    saved = str([list(collect.saved_rows(saver.folder, name)) for name in ("day", "place", "inspection")])
    assert not any(private in saved for private in ("555-0100", "PAT DOE", "pat@example.com"))
    assert "Follow-Up Notice Issued: Yes" in saved


def test_only_food_is_opened(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hotels, pools, child care and cannabis are listed but not asked about; a versioned food type is."""
    left_out = ("Hotel/Motel (21-99 Rooms)", "Swimming Pool", "Child/Elder Care", "Retail MM")
    entries = [_entry(str(number), "TEST PLACE", kind) for number, kind in enumerate(left_out)]
    entries.append(_entry("9", "TEST CAFE", "Food Service 2.00"))
    sent = _site(monkeypatch, [_search(*entries)], {"9": NONE_LISTED})
    tulsa.fetch(saver, DAY)
    assert [asked["facilityID"] for asked in sent[1:]] == ["9"]
    assert list(tulsa.read(saver.folder)) == []


def test_every_page_of_a_search(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A search past the most one page holds is turned, from the row after the last one read."""
    entries = [_entry(str(number), "TEST POOL", "Spa") for number in range(MORE_THAN_A_PAGE)]
    first = _search(*entries[: tulsa.PAGE_ROWS], total=MORE_THAN_A_PAGE)
    second = _search(*entries[tulsa.PAGE_ROWS :], total=MORE_THAN_A_PAGE, start=MORE_THAN_A_PAGE)
    sent = _site(monkeypatch, [first, second], {})
    tulsa.fetch(saver, DAY)
    assert [asked["startrow"] for asked in sent] == ["1", str(MORE_THAN_A_PAGE)]
    assert len(list(collect.saved_rows(saver.folder, "day"))) == MORE_THAN_A_PAGE


def test_search_asks_for_one_day(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The day is at both ends, and nothing found is a normal answer."""
    sent = _site(monkeypatch, [_search()], {})
    tulsa.fetch(saver, DAY)
    assert sent[0]["startDate"] == sent[0]["endDate"] == f"03/02/2026 {tulsa.MIDNIGHT}"
    assert (sent[0]["maxrows"], sent[0]["establishment"]) == (str(tulsa.PAGE_ROWS), "")
    assert list(tulsa.read(saver.folder)) == []


def test_stopped_fetch_asks_once(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A later fetch copies the day's list, the place's page and the inspection."""
    _site(monkeypatch, [_search(_entry("8", "TEST CART"))], _visit_pages())
    tulsa.fetch(saver, DAY)
    again = collect.start(saver.folder.with_name("agency"), "archiver/1", 1, 0)
    sent = _site(monkeypatch, [], {})
    tulsa.fetch(again, DAY)
    assert sent == []
    assert [visit.id for visit in tulsa.read(again.folder)] == ["81"]


def test_page_behind_the_search_asked_daily(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An inspection listed before the place's page shows it is picked up on a later day, and asked once a day."""
    listed, behind = [_search(_entry("7", "TEST CAFE"))], {**_visit_pages(), "7": _history("7", ("70", EARLIER))}
    folder = saver.folder.with_name("agency")
    _site(monkeypatch, listed, behind)
    tulsa.fetch(saver, DAY)
    assert list(tulsa.read(saver.folder)) == []
    same_day = collect.start(folder, "archiver/1", 1, 0)
    sent = _site(monkeypatch, listed, _visit_pages())
    tulsa.fetch(same_day, DAY)
    assert "doViewAll" not in {asked.get("action") for asked in sent}
    monkeypatch.setattr(forms, "today_utc", lambda: datetime(DAY.year + 1, 1, 1, tzinfo=UTC))
    later = collect.start(folder, "archiver/1", 1, 0)
    tulsa.fetch(later, DAY)
    assert [visit.id for visit in tulsa.read(later.folder)] == ["71"]


@pytest.mark.parametrize(
    ("shown", "error"),
    [
        (_search(_entry("7", "TEST CAFE"), total=2), collect.SourceError),
        (_search(total=1), collect.SourceError),
        (_search(day=EARLIER), WrongPageError),
        (_search(start=2), WrongPageError),
        ("<p>Sorry</p>", WrongPageError),
    ],
    ids=["fewer_rows", "no_rows", "other_day", "other_row", "error_page"],
)
def test_bad_search_stops(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, shown: str, error: type[Exception]
) -> None:
    """Another search's page, or fewer rows than counted, is never taken for the day's list."""
    _site(monkeypatch, [shown, _search(total=2, start=2)], _visit_pages())
    with pytest.raises(error):
        tulsa.fetch(saver, DAY)


@pytest.mark.parametrize(
    ("number", "shown", "error"),
    [
        ("7", _history("6", ("61", DAY)), WrongPageError),
        ("7", "<div id='searchResults'>Sorry</div>", collect.SourceError),
        ("71", _inspection("72"), WrongPageError),
        ("71", _inspection("71", day=EARLIER), WrongPageError),
        ("71", _inspection("71").replace("inspectionInfo", "other"), collect.SourceError),
        ("71", _inspection("71").replace("Actions Taken:", "Other:"), collect.SourceError),
        ("71", _inspection("71").replace("violationTypes", "other", 1), collect.SourceError),
        ("71", _inspection("71").replace("No violations exist", "Sorry"), collect.SourceError),
    ],
    ids=[
        "other_place",
        "no_history",
        "other_inspection",
        "other_date",
        "no_details",
        "no_actions",
        "group_missing",
        "empty_group",
    ],
)
def test_bad_detail_stops(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, number: str, shown: str, error: type[Exception]
) -> None:
    """A page for another place or inspection, or with a part missing, is not saved."""
    _site(monkeypatch, [_search(_entry("7", "TEST CAFE"))], {**_visit_pages(), number: shown})
    with pytest.raises(error):
        tulsa.fetch(saver, DAY)
    saved = json.dumps([list(collect.saved_rows(saver.folder, "inspection"))])
    assert saved == "[[]]"


@pytest.mark.parametrize(
    ("actions", "result"),
    [
        ("Action: Voluntary Closure; Warnings Issued: 4", "Voluntary Closure"),
        ("Follow-Up Notice Issued: Yes", "Compliant"),
        ("None", "Compliant"),
    ],
)
def test_recorded_closure_outranks_the_result(actions: str, result: str) -> None:
    """The department can call a visit compliant and still record that the place closed."""
    row = {"Inspection": "1", "Place": "2", "Date": "2026-06-10", "Result": "Compliant", "Actions": actions}
    assert tulsa._visit({**row, "Purpose": "Routine", "Findings": []}, {}).result == result  # noqa: SLF001 - the one rule
