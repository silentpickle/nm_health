# Copyright (c) 2026 nm_health contributors
"""Washington, DC: the day's search and each inspection's report."""

import gzip
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, washington_dc
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError

DAY = date(2026, 3, 2)
PRINTED_DAY = "Monday, March 02, 2026"
SIGN_IN = "wguid=1&wgunm=someone&wgdmn=2"
Core, Foundation, Priority = "Clean it.", "Label it. Pf", "Keep it cold. P"


def _link(number: int, day: str = PRINTED_DAY, kind: str = "Routine") -> str:
    href = f"../lib/_paper_food_inspection_report.cfm?inspectionID={number}&{SIGN_IN}"
    return f"<li><a href='{href}'>{kind}: {day}</a> (HTML)</li>"


def _place(name: str, *links: str, kind: str = "Delicatessen", permit: int = 7) -> str:
    return (
        f"<li><h3><a href='?a=inspections&permitID={permit}'>{name}</a></h3>"
        f"1 MAIN ST NW WASHINGTON, DC 20001<br />Ward: Ward 1 | Quad: NW<br />Type: {kind}"
        f"<div id='divInspectionSearchResultsListing'><ul>{''.join(links)}</ul></div></li>"
    )


def _search(*places: str, none: str = "") -> Page:
    box = f"<div id='divInspectionSearchResults'><h2>Results</h2>{none}<ul>{''.join(places)}</ul></div>"
    return Page(washington_dc.SEARCH_URL, f"<html><body>{box}</body></html>".encode())


def _part(label: str, value: str) -> str:
    return f"<div class='container'><span>{label}</span>{value}</div>"


def _item(number: int, marked: set[int], repeated: int) -> str:
    chosen = "text-decoration:underline"
    out = number in marked
    answers = (
        f"<td style='{'' if out else chosen}'>IN</td><td style='{chosen if out else ''}'>OUT</td><td></td><td></td>"
    )
    boxes = "".join(
        f"<td><div style='background-color:#{'000000' if ticked else 'FFFFFF'}'>&nbsp;</div></td>"
        for ticked in (False, number == repeated)
    )
    return f"<tr>{answers}<td>{number}.</td><td>Item {number}</td>{boxes}</tr>"


@dataclass(frozen=True)
class Written:
    """What one made-up report says."""

    name: str = "TEST CAFE"
    cited: tuple[tuple[int, str], ...] = ()
    counts: tuple[int, int, int] | None = None
    repeat: int = 0
    said: str = ""
    also_out: int = 0
    kind: str = "Routine"


def _report(written: Written | None = None) -> Page:
    w = written or Written()
    name, cited, counts, said = w.name, w.cited, w.counts, w.said
    rules = [rule for _, rule in cited]
    counts = counts or (rules.count(Priority), rules.count(Foundation), rules.count(Core))
    header = (
        _part("Establishment Name", f"&nbsp;{name}")
        + _part("Telephone", "555-555-0100")
        + _part("License Holder", "A PERSON")
        + "<div class='container'><span>Date of Inspection</span><div>&nbsp;03</div><span>/</span>"
        "<div>&nbsp;02</div><span>/</span><div>&nbsp;2026</div></div>"
        f"<span>&nbsp;Type of Inspection</span><div>&nbsp;{w.kind}</div>"
    )
    tallies = "".join(
        f"<tr><td><b>{kind}</b> Violations</td><td>&nbsp;{n}</td><td>COS</td><td>0</td><td>R</td><td>0</td></tr>"
        for kind, n in zip(washington_dc.KINDS, counts, strict=True)
    )
    marked = {number for number, _ in cited} | {w.also_out}
    checklist = "".join(_item(n, marked, w.repeat) for n in range(1, washington_dc.ITEMS + 1))
    seen = "".join(
        f"<tr><td>{n}. - Seen at {n}, call 555-555-0100.</td><td>&nbsp;100.{n}</td><td>{rule}</td></tr>"
        for n, rule in cited
    )
    observations = f"<tr><td>OBSERVATIONS</td><td>25 DCMR</td><td>CORRECTIVE ACTIONS</td></tr>{seen}"
    comments = f"<tr><td><b>Inspector Comments:</b><br />CFPM A PERSON<br />{said}</td></tr>"
    signed = "<table><tr><td>AN INSPECTOR</td><td>607</td></tr></table>"
    body = (
        f"{header}<table>{tallies}</table><table>{checklist}</table><table>{observations}</table>"
        f"<table>{comments}</table>{signed}"
    )
    return Page("https://example.test/report", f"<html><body>{body}</body></html>".encode())


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day."""
    monkeypatch.setattr(washington_dc, "today_utc", lambda: datetime(DAY.year, DAY.month, DAY.day, tzinfo=UTC))
    monkeypatch.setattr(washington_dc, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _site(monkeypatch: pytest.MonkeyPatch, search: Page, report: Callable[[str], Page]) -> list[str]:
    """Answer searches with one page and each report with report(number); returns what was asked."""
    asked: list[str] = []

    def send(_session: object, url: str, form: bytes | None) -> Page:
        if form is not None:
            asked.append(parse_qs(form.decode())["startDate"][0])
            return search
        number = parse_qs(url.partition("?")[2])["inspectionID"][0]
        asked.append(number)
        return report(number)

    monkeypatch.setattr(forms.Session, "_send", send)
    return asked


def _saved(saver: collect.Saver) -> str:
    bodies = [gzip.decompress(path.read_bytes()).decode() for path in saver.folder.glob("*.gz")]
    return " ".join(bodies + [entry["url"] for entry in saver.files])


def test_violations_are_read(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each violation has its item, section, note and the agency's Priority flag; repeats are said."""
    cited = ((15, Priority), (23, Foundation), (49, Core))
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(Written(cited=cited, repeat=23)))
    washington_dc.fetch(saver, DAY)
    [visit] = washington_dc.read(saver.folder)
    assert (visit.id, visit.place_id, visit.date, visit.kind) == ("11", "7", "2026-03-02", "Routine")
    assert (visit.name, visit.zip, visit.result) == ("TEST CAFE", "20001", washington_dc.NO_RESULT)
    assert visit.link == "https://dc.healthinspections.us/?a=inspections&permitID=7"
    assert [(f.text, f.code, f.serious) for f in visit.findings] == [
        ("Item 15", "100.15", True),
        ("Item 23", "100.23", False),
        ("Item 49", "100.49", False),
    ]
    assert visit.findings[1].note == "Seen at 23, call [phone removed]. (Repeat violation)"


def test_clean_inspection(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report with nothing cited gives a visit without findings."""
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report())
    washington_dc.fetch(saver, DAY)
    assert [visit.findings for visit in washington_dc.read(saver.folder)] == [()]


def test_marked_out_without_a_note(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An item marked OUT with no observation is still listed."""
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(Written(also_out=38)))
    washington_dc.fetch(saver, DAY)
    [visit] = washington_dc.read(saver.folder)
    assert [f.text for f in visit.findings] == ["Item 38"]


def test_closing_words_are_kept_as_said(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sentence about closing in other words than the usual ones is shown, and no result claims a closure."""
    said = "Thank you. This establishment is closed until restored."
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(Written(said=said)))
    washington_dc.fetch(saver, DAY)
    [visit] = washington_dc.read(saver.folder)
    assert [(f.text, f.note) for f in visit.findings] == [
        ("Inspector Comments", "This establishment is closed until restored.")
    ]
    assert visit.result == washington_dc.NO_RESULT


@pytest.mark.parametrize(
    ("kind", "said", "result"),
    [
        ("Follow-up", "SUMMARY SUSPENSION for no hot water.", washington_dc.SUSPENDED),
        ("Routine", "CFPM Exp. 11/08/2026. SUMMARY SUSPENSION is issued due to pests.", washington_dc.SUSPENDED),
        ("Complaint", "Your Restaurant Total has been closed for a violation.", washington_dc.SUSPENDED),
        ("Routine", "Failure to correct may lead to summary suspension.", washington_dc.NO_RESULT),
        ("Restoration", "Delicatessen License restored.", washington_dc.RESTORED),
        ("Restoration", "Approved for the restoration of the license.", washington_dc.RESTORED),
        ("Restoration", "SUMMARY SUSPENSION of 03/01/2026 was corrected. License restored.", washington_dc.RESTORED),
        ("Restoration", "5 calendar day notices have been corrected.", washington_dc.NO_RESULT),
        (
            "Restoration",
            "Delicatessen license has not been restored. SUMMARY SUSPENSION for no hot water.",
            washington_dc.STILL_SUSPENDED,
        ),
        ("Follow-up", "Food establishment has been restored.", washington_dc.RESTORED),
        (
            "Complaint",
            "SUMMARY SUSPENSION for pests. In order for license to be restored, a fee.",
            washington_dc.SUSPENDED,
        ),
        ("Routine", "Hot water was restored. The license may be suspended.", washington_dc.NO_RESULT),
    ],
    ids=[
        "suspended_first",
        "suspended_later",
        "has_been_closed",
        "only_a_warning",
        "license_restored",
        "approved_to_reopen",
        "restored_after_suspension",
        "restoration_unsaid",
        "restoration_refused",
        "restored_at_follow_up",
        "how_to_be_restored",
        "only_water_restored",
    ],
)
def test_closures_and_reopenings(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, kind: str, said: str, result: str
) -> None:
    """A suspension closes a place and a restoration reopens it; a warning about one does neither."""
    search = _search(_place("TEST CAFE", _link(11, kind=kind)))
    _site(monkeypatch, search, lambda _: _report(Written(kind=kind, said=said)))
    washington_dc.fetch(saver, DAY)
    assert [visit.result for visit in washington_dc.read(saver.folder)] == [result]


def test_private_fields_are_not_saved(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """No phone, licence holder, inspector, manager or sign-in detail reaches the saved files."""
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(Written(cited=((15, Core),))))
    washington_dc.fetch(saver, DAY)
    saved = _saved(saver)
    for private in ("555-555-0100", "A PERSON", "AN INSPECTOR", "607", "wguid", "someone"):
        assert private not in saved


@pytest.mark.parametrize("name", ["12-VENDOR-A PERSON", "12 - Vendor- A PERSON", "-12 VENDOR A PERSON"])
def test_vendor_keeps_no_name_or_home(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """A mobile vendor is known by number: the listed name is a person's and the address a home."""
    search = _search(_place(name, _link(11), kind="Mobile Vending"))
    _site(monkeypatch, search, lambda _: _report(Written(name=name)))
    washington_dc.fetch(saver, DAY)
    [visit] = washington_dc.read(saver.folder)
    assert (visit.name, visit.address) == ("Mobile vendor 12", "")
    assert "A PERSON" not in _saved(saver)


def test_several_places_and_reports_asked_once(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every listed inspection is read, and a later fetch asks for no report it has."""
    search = _search(_place("TEST CAFE", _link(11), _link(12)), _place("TEST DINER", _link(13), permit=8))
    asked = _site(monkeypatch, search, lambda n: _report(Written(name="TEST DINER" if n == "13" else "TEST CAFE")))
    washington_dc.fetch(saver, DAY)
    assert [visit.id for visit in washington_dc.read(saver.folder)] == ["11", "12", "13"]
    collect.finish(saver, saver.folder.with_name("agency"))
    again = collect.start(saver.folder.with_name("agency"), "archiver/1", 1, 0)
    washington_dc.fetch(again, DAY)
    assert [a for a in asked if "/" not in a] == ["11", "12", "13"]


def test_nothing_found(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A day without inspections is a normal answer."""
    _site(monkeypatch, _search(none=washington_dc.NONE_FOUND), lambda _: _report())
    washington_dc.fetch(saver, DAY)
    assert not list(washington_dc.read(saver.folder))


def test_answer_without_results_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page with neither places nor word that there are none is not read as an empty day."""
    _site(monkeypatch, _search(), lambda _: _report())
    with pytest.raises(SourceError):
        washington_dc.fetch(saver, DAY)


def test_counts_that_do_not_match_stop(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report that counts more violations than it shows stops the fetch."""
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(Written(counts=(1, 0, 0))))
    with pytest.raises(SourceError):
        washington_dc.fetch(saver, DAY)


def test_miscounted_report_that_agrees_with_its_checklist(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The count is one short, but the items written up are the items marked OUT: all are kept."""
    written = Written(cited=((16, Priority), (54, Core)), counts=(1, 0, 0))
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(written))
    washington_dc.fetch(saver, DAY)
    [visit] = washington_dc.read(saver.folder)
    assert len(visit.findings) == len(written.cited)


def test_violation_numbered_past_the_checklist_is_kept(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An expired license is written up as item 62, which the checklist lacks and the count leaves out."""
    written = Written(cited=((2, Priority), (62, Foundation)), counts=(1, 0, 0))
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(written))
    washington_dc.fetch(saver, DAY)
    [visit] = washington_dc.read(saver.folder)
    assert [finding.text for finding in visit.findings][1:] == [Foundation]


def test_miscounted_report_with_another_item_marked_stops(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither the count nor the checklist agrees with what is written up."""
    written = Written(cited=((16, Priority),), counts=(2, 0, 0), also_out=54)
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11))), lambda _: _report(written))
    with pytest.raises(SourceError):
        washington_dc.fetch(saver, DAY)


def test_link_outside_the_list_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report link the listed places don't account for stops the fetch."""
    stray = _search(_place("TEST CAFE", _link(11)))
    stray = Page(stray.url, stray.body.replace(b"</body>", f"<ul>{_link(99)}</ul></body>".encode()))
    _site(monkeypatch, stray, lambda _: _report())
    with pytest.raises(SourceError):
        washington_dc.fetch(saver, DAY)


@pytest.mark.parametrize(
    ("search", "report"),
    [
        (_search(_place("TEST CAFE", _link(11, "Sunday, March 01, 2026"))), _report()),
        (_search(_place("TEST CAFE", _link(11))), _report(Written(name="TEST DINER"))),
    ],
    ids=["another_day", "another_place"],
)
def test_wrong_page_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, search: Page, report: Page) -> None:
    """A list for another day, or a report for another place, is asked for again and then refused."""
    _site(monkeypatch, search, lambda _: report)
    with pytest.raises(WrongPageError):
        washington_dc.fetch(saver, DAY)


def test_day_at_the_limit_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A day longer than any list seen whole may be cut short."""
    monkeypatch.setattr(washington_dc, "MOST_A_DAY", 2)
    _site(monkeypatch, _search(_place("TEST CAFE", _link(11), _link(12))), lambda _: _report())
    with pytest.raises(SourceError):
        washington_dc.fetch(saver, DAY)
