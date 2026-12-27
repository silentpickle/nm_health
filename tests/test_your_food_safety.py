# Copyright (c) 2026 nm_health contributors
"""Ohio districts on yourfoodsafety.com: the monthly lists, each place's inspections and what each one cited."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, your_food_safety
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.your_food_safety import NONE_FOUND, County, Page

TODAY, SINCE = date(2026, 3, 20), date(2026, 2, 10)
COUNTY = County("greene", temporary=False)
Form = dict[str, str]
DASH = "- - - - - - - - - -"
RULE = "3717-1-04.5(A)"


def _reply(box: str, content: str) -> Page:
    """An answer as the site sends it, after its debugging lines."""
    records = ["210:: This is a test.", NONE_FOUND, content] if box == "AsideContent" else [content]
    sent = "".join(
        f"UPDATE<!--FIELD-->{box}<!--FIELD-->HTML<!--FIELD-->{record}<!--FIELD--><!--LINE-->" for record in records
    )
    return Page(COUNTY.service_url, sent.encode())


def _listed(number: int, name: str, kind: str = "FRF", note: str = "") -> str:
    asked = f"var cEntityGUID;cEntityGUID='AB-{number}';var cEntityCNO;cEntityCNO='{number}';x('&cEntityType={kind}&')"
    under = [*([note] if note else []), "1 MAIN ST", "XENIA, OH 45385"]
    rows = "".join(f"<tr><td>&nbsp;</td><td>{line}</td></tr>" for line in under)
    return f'<tr><td><a href="#" onclick="{asked}">{name}</a></td></tr><tr></tr>{rows}'


def _list(*places: str) -> Page:
    return _reply("AsideContent", f"<table><tr>{''.join(places)}</table>")


def _history(name: str, *past: tuple[str, str]) -> Page:
    rows = "".join(
        f"<tr><td><a href='#' onclick=\"var pcInspectionGUID;pcInspectionGUID='{guid}';"
        f"var pcInspectionTable;pcInspectionTable='FRFFIN';\">{day}</a></td><td>&nbsp;</td><td>Standard</td></tr>"
        for guid, day in past
    )
    return _reply("InspectionContent", f"<p><b>{name}</b></p><table><tr><th>Inspection Date</th></tr>{rows}</table>")


def _detail(name: str, day: str, codes: str = "", counts: tuple[int, int] = (0, 0), comments: str = "") -> Page:
    total, critical = counts
    content = (
        f"<div><a href='#'>Close [X]</a></div><hr><center><strong>{name}</strong></center><br>Date: {day}<br>"
        f"Violation List: {codes}<br>Number of Violations: {total}<br>Number of Critical Violations: {critical}<br>"
        f"&nbsp;<br>Comments: <div><div>{comments}</div></div><br>"
    )
    return _reply("InspectionDetailsContent", content)


COMMENTS = (
    f"Report sent to a@b.com<br>{DASH}<br>*CRITICAL VIOLATION*<br>{RULE}<br>Clean surfaces.<br><br>"
    f"Slicer dirty, call 937-555-0100.<br>{DASH}<br>3717-1-06.4(A)<br>Repairing.<br><br>Broken tile.<br>{DASH}<br>"
)
DIRTY = _detail("DIRTY CAFE", "03/02/2026", "*04.5.A,,,06.4.A", (2, 1), COMMENTS)
CLEAN = _detail("CLEAN CAFE", "02/11/2026")


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day."""
    for module in (your_food_safety, forms):
        monkeypatch.setattr(module, "today_utc", lambda: datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC))
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(your_food_safety, "PAUSE_SECONDS", 0)
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _site(monkeypatch: pytest.MonkeyPatch, reply: Callable[[Form], Page]) -> list[Form]:
    """Answer every form with reply(form); returns the forms sent."""
    sent: list[Form] = []

    def send(_session: object, _url: str, form: bytes | None) -> Page:
        filled = {name: values[0] for name, values in parse_qs((form or b"").decode(), keep_blank_values=True).items()}
        sent.append(filled)
        return reply(filled)

    monkeypatch.setattr(forms.Session, "_send", send)
    return sent


def _county(form: Form) -> Page:
    """February lists the clean cafe, March the dirty one."""
    if form["FunctionName"] == "SearchForPlaces":
        lists = {"2026-02-01": _list(_listed(1, "CLEAN CAFE")), "2026-03-01": _list(_listed(2, "DIRTY CAFE"))}
        return lists[form["pcShowInspectionOnlyStartDate"]]
    if form["FunctionName"] == "SearchForInspections":
        histories = {
            "1": _history("CLEAN CAFE", ("C-1", "02/11/2026"), ("C-0", "01/05/2026")),
            "2": _history("DIRTY CAFE", ("D-1", "03/02/2026")),
        }
        return histories[form["cEntityCNO"]]
    return {"C-1": CLEAN, "D-1": DIRTY}[form["pcInspectionGUID"]]


def test_every_month_and_inspection_since(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Each month is listed, only inspections since the date are opened, and counts and findings are read."""
    sent = _site(monkeypatch, _county)
    COUNTY.fetch(saver, SINCE)
    assert [form.get("pcInspectionGUID") for form in sent if "pcInspectionGUID" in form] == ["C-1", "D-1"]
    assert (sent[0]["pcShowInspectionOnlyEndDate"], sent[0]["plShowFST"]) == ("2026-02-28", "false")
    clean, dirty = COUNTY.read(saver.folder)
    assert (clean.id, clean.place_id, clean.date, clean.findings) == ("c-1", "frf-1", "2026-02-11", ())
    assert (dirty.address, dirty.city, dirty.zip, dirty.link) == ("1 MAIN ST", "XENIA", "45385", COUNTY.page_url)
    assert [(f.code, f.text, f.serious) for f in dirty.findings] == [
        (RULE, "Clean surfaces.", True),
        ("3717-1-06.4(A)", "Repairing.", False),
    ]
    saved = str(list(collect.saved_rows(saver.folder, "inspection")))
    assert "a@b.com" not in saved
    assert "555-0100" not in saved


def test_nothing_found(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Months with no places give no visits."""
    sent = _site(monkeypatch, lambda _form: _list())
    COUNTY.fetch(saver, SINCE)
    assert len(sent) == len(("February", "March"))
    assert not list(COUNTY.read(saver.folder))


def test_place_without_history_yet(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A listed place whose history says nothing is found opens no inspection."""

    def reply(form: Form) -> Page:
        if form["FunctionName"] == "SearchForPlaces":
            return _list(_listed(3, "NEW CART", "FSM", "(Mobile)"))
        return _reply("InspectionContent", NONE_FOUND)

    _site(monkeypatch, reply)
    COUNTY.fetch(saver, SINCE)
    assert not list(COUNTY.read(saver.folder))
    assert next(iter(collect.saved_rows(saver.folder, "list")))["Street"] == "1 MAIN ST"


def test_later_fetch_keeps_saved_inspections(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A later day asks for the lists and recent places again, never for a saved inspection."""
    _site(monkeypatch, _county)
    COUNTY.fetch(saver, SINCE)
    collect.finish(saver, tmp_path / "agency")
    for module in (your_food_safety, forms):
        monkeypatch.setattr(module, "today_utc", lambda: datetime(2026, 3, 21, tzinfo=UTC))
    sent = _site(monkeypatch, _county)
    COUNTY.fetch(collect.start(tmp_path / "agency", "archiver/1", 1, 0), SINCE)
    assert [form["FunctionName"] for form in sent] == ["SearchForPlaces"] * 2 + ["SearchForInspections"] * 2


@pytest.mark.parametrize("counts", [(3, 1), (2, 0)])
def test_count_that_does_not_match(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, counts: tuple[int, int]
) -> None:
    """Another number of violations or critical ones than the page prints stops the fetch."""
    wrong = _detail("DIRTY CAFE", "03/02/2026", "*04.5.A,06.4.A", counts, COMMENTS)
    _site(monkeypatch, lambda form: wrong if form.get("pcInspectionGUID") == "D-1" else _county(form))
    with pytest.raises(SourceError, match="the page counts"):
        COUNTY.fetch(saver, SINCE)


@pytest.mark.parametrize(
    ("listed", "rule"), [("02.G.", "901:3-4-02.G()"), ("20..", "3717-1-20.()"), ("01..", "VR01.()")]
)
def test_rule_without_a_letter(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, listed: str, rule: str) -> None:
    """A rule number listed with a part blank is still matched to its comments."""
    comments = f"{DASH}<br>{rule}<br>Display the license.<br>Not posted.<br>{DASH}<br>"
    page = _detail("DIRTY CAFE", "03/02/2026", listed, (1, 0), comments)
    _site(monkeypatch, lambda form: page if form.get("pcInspectionGUID") == "D-1" else _county(form))
    COUNTY.fetch(saver, SINCE)
    [finding] = [finding for visit in COUNTY.read(saver.folder) for finding in visit.findings]
    assert (finding.code, finding.text, finding.note) == (rule, "Display the license.", "Not posted.")


def test_longer_rule_number_is_another_rule(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A listed "04.5.A" isn't the rule 3717-1-104.5(A)."""
    comments = f"{DASH}<br>3717-1-104.5(A)<br>Another rule.<br>{DASH}<br>"
    page = _detail("DIRTY CAFE", "03/02/2026", "04.5.A", (1, 0), comments)
    _site(monkeypatch, lambda form: page if form.get("pcInspectionGUID") == "D-1" else _county(form))
    with pytest.raises(SourceError, match="no comment block"):
        COUNTY.fetch(saver, SINCE)


def test_violation_without_its_block(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A listed item that the comments don't explain stops the fetch."""
    wrong = _detail("DIRTY CAFE", "03/02/2026", "03.1.A", (1, 0), COMMENTS)
    _site(monkeypatch, lambda form: wrong if form.get("pcInspectionGUID") == "D-1" else _county(form))
    with pytest.raises(SourceError, match="no comment block"):
        COUNTY.fetch(saver, SINCE)


def test_wrong_inspection_page(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page for another day than the one asked for is refused."""
    wrong = _detail("DIRTY CAFE", "03/09/2026")
    _site(monkeypatch, lambda form: wrong if form.get("pcInspectionGUID") == "D-1" else _county(form))
    with pytest.raises(WrongPageError):
        COUNTY.fetch(saver, SINCE)


def test_missing_answer_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A reply without the list is not an empty list."""
    _site(monkeypatch, lambda _form: _reply("AsideContent", "Server busy"))
    with pytest.raises(SourceError, match="answers for AsideContent"):
        COUNTY.fetch(saver, SINCE)


def test_two_counties_with_their_own_ids() -> None:
    """Each district is an agency of its own."""
    assert [agency.id for agency in your_food_safety.AGENCIES] == ["mahoning-county", "greene-county-oh"]
