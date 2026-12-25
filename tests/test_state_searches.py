# Copyright (c) 2026 nm_health contributors
"""The states' shared inspection search: reading its pages, turning them, and asking for what was cited."""

from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, state_searches
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.not_food import POOL_RULES
from nm_health.agencies.state_searches import BELOW_PASSING, IN, NO_RESULT, OUT, PASSING, Search

DAY = date(2026, 3, 2)
Form = dict[str, str]
URL = "https://example.test/search"
STATE = Search(URL, state_searches.PENNSYLVANIA)
CITED_PART = state_searches.CITED_PART
HEADINGS = ("Name / Address", "Most Recent Inspection", "Inspection Type", "Compliance", "", "")


def _button(row: int) -> str:
    return f"ctl00$MainContent$gvInspections$ctl{row:02d}$lnkViolations"


def _line(name: str, row: int, cited: str = "", compliance: str = "In", number: str = "") -> str:
    """A row of the list, with the past inspections the software hides inside it."""
    place = f"{name}<BR><div>1 MAIN  ST  ERIE, PA 16501 </div> <div>814-555-0100 </div>"
    violations = (
        f"""<a id="x_lnkViolations_{row}" href='javascript:Go(new Options("{_button(row)}", ""))'>{cited}</a>"""
    )
    pages = "<tr class='GridPager'><td><span>1</span></td></tr>"  # a long history has pages of its own
    past = f"<table><tr nonformattednameaddress='x'><td>1/1/2020</td></tr>{pages}</table>"
    history = f'<a key="{number}" inspectionsequencekey="7">Past</a>' if number else ""
    cells = (place, "03/02/2026", "Regular", compliance, violations, history + past)
    return f"<tr nonformattednameaddress='{name}'>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>"


def _list(*lines: str, total: int, number: int = 1) -> Page:
    head = "<tr>" + "".join(f"<th>{heading}</th>" for heading in HEADINGS) + "</tr>"
    pager = f"<tr class='GridPager'><td><table><tr><td><span>{number}</span></td></tr></table></td></tr>"
    grid = f"<table id='{state_searches.GRID}'>{head}{''.join(lines)}{pager}</table>"
    return _page(f"{grid}<span class='summaryRow'>{total:,} record(s) found.</span>")


def _page(content: str) -> Page:
    return Page(URL, f"<html><body><form><input name='seen' value='1'/>{content}</form></body></html>".encode())


def _cited(name: str, day: str = "3/2/2026", codes: tuple[str, ...] = ("4-601.11",)) -> Page:
    part = f"{CITED_PART}rptViolations_"
    rows = "".join(
        f"<tr><td><span id='{part}lblRegulatorCodeType_{n}'>{code}</span>"
        f"<div id='{part}pnlCodeExplanation_{n}'><div><span>Code Explanation</span><div> Clean -- surfaces </div></div></div>"
        f"<div id='{part}pnlComments_{n}'><span>Inspector Comments</span><br/> --Slicer -- dirty. </div></td></tr>"
        for n, code in enumerate(codes)
    )
    header = f"<span id='{CITED_PART}lblHeader'>Inspection Violations: {day}</span>"
    place = f"<span id='{CITED_PART}lblFacilityInformation'>{name} 1 MAIN ST</span>"
    return _page(f"{header}{place}<table>{rows}</table>")


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day."""
    monkeypatch.setattr(state_searches, "today_utc", lambda: datetime(DAY.year, DAY.month, DAY.day, tzinfo=UTC))
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _site(monkeypatch: pytest.MonkeyPatch, reply: Callable[[Form], Page]) -> list[Form]:
    """Answer every form with reply(form), and the first visit with an empty one; returns the forms sent."""
    sent: list[Form] = []

    def send(_session: object, _url: str, form: bytes | None) -> Page:
        if form is None:
            return _page("")
        filled = {name: values[0] for name, values in parse_qs(form.decode()).items()}
        sent.append(filled)
        return reply(filled)

    monkeypatch.setattr(forms.Session, "_send", send)
    return sent


def _pressed(form: Form) -> str:
    return form.get("__EVENTARGUMENT") or form.get("__EVENTTARGET") or "Search"


def test_every_page_and_only_cited_opened(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """All pages are read, violations are asked for only where counted, and no phone number is saved."""
    first = _list(_line("CLEAN", 2), _line("CITED", 3, "Violation(s) 1", "Out", number="55"), total=3)
    answers = {"Search": first, "Page$2": _list(_line("LAST", 2), total=3, number=2), _button(3): _cited("CITED")}
    sent = _site(monkeypatch, lambda form: answers[_pressed(form)])
    STATE.fetch(saver, DAY)
    assert [_pressed(form) for form in sent] == ["Search", _button(3), "Page$2"]
    clean, cited, last = STATE.read(saver.folder)
    assert [(v.name, v.result, v.findings) for v in (clean, last)] == [("CLEAN", IN, ()), ("LAST", IN, ())]
    assert (cited.id, cited.place_id, cited.result) == ("2026-03-02-55", "7", OUT)
    assert (cited.address, cited.zip) == ("1 MAIN ST ERIE, PA 16501", "16501")
    assert [(f.code, f.text, f.note) for f in cited.findings] == [("4-601.11", "Clean -- surfaces", "Slicer -- dirty.")]
    assert "555-0100" not in str(list(collect.saved_rows(saver.folder, "inspections")))


def test_twin_inspections_both_kept(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Two licenses at one address look the same in the list, across pages too; each keeps its own violations."""
    twins = [_line("INN", row, "Violation(s) 1") for row in (2, 3)]
    pages = {"Search": _list(*twins, total=3), "Page$2": _list(twins[0], total=3, number=2)}
    codes = iter(("first", "second", "third"))
    _site(monkeypatch, lambda form: pages.get(_pressed(form)) or _cited("INN", codes=(next(codes),)))
    STATE.fetch(saver, DAY)
    visits = list(STATE.read(saver.folder))
    assert [finding.code for visit in visits for finding in visit.findings] == ["first", "second", "third"]
    assert len({visit.id for visit in visits}) == len(visits)
    assert len({visit.place_id for visit in visits}) == 1


def test_numbered_inspection_listed_twice_is_one(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The state's own number says it is the same inspection."""
    twice = [_line("INN", row, number="55") for row in (2, 3)]
    _site(monkeypatch, lambda _form: _list(*twice, total=2))
    STATE.fetch(saver, DAY)
    assert [visit.id for visit in STATE.read(saver.folder)] == ["2026-03-02-55"]


def test_search_asks_for_one_day_and_choice(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The form goes back whole, with the day at both ends and the state's own choice."""
    sent = _site(monkeypatch, lambda _form: _page("There are no records to display"))
    Search(URL, state_searches.UNGRADED, {"ddlClassification": "Food"}).fetch(saver, DAY)
    typed = {"dteInspectionBeginDate$txtDate": "03/02/2026", "dteInspectionEndDate$txtDate": "03/02/2026"}
    typed |= {"ddlClassification": "Food", "btnSearch": "Search"}
    assert sent == [{"seen": "1", **{state_searches.CONTENT + name: value for name, value in typed.items()}}]


def test_first_word_gets_a_working_form(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The software answers visitors it doesn't know with a broken form; we still say who we are."""
    agents: list[str] = []

    def send(session: forms.Session[Page], _url: str, _form: bytes | None) -> Page:
        agents.append(session.user_agent)
        return _page("There are no records to display")

    monkeypatch.setattr(forms.Session, "_send", send)
    STATE.fetch(saver, DAY)
    assert set(agents) == {"Mozilla/5.0 (compatible; archiver/1)"}


@pytest.mark.parametrize(
    ("total", "stops"), [(state_searches.MOST_FOUND - 1, False), (state_searches.MOST_FOUND, True)], ids=["under", "at"]
)
def test_full_search_stops(total: int, *, stops: bool) -> None:
    """A search that found as many as it can show may have left some out."""
    page = _list(total=total)
    if not stops:
        assert state_searches._found(page) == total  # noqa: SLF001 - reading 499 rows through the whole fetch says no more
        return
    with pytest.raises(collect.SourceError, match="may leave some out"):
        state_searches._found(page)  # noqa: SLF001


def test_missing_rows_stop(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """More rows than the search counted means we misread the pages."""
    _site(monkeypatch, lambda _form: _list(_line("ONE", 2), _line("TWO", 3), total=1))
    with pytest.raises(collect.SourceError, match="got 2 rows"):
        STATE.fetch(saver, DAY)


@pytest.mark.parametrize(
    "shown",
    [_cited("OTHER"), _cited("CITED", "3/3/2026"), _cited("CITED", "13/2/2026"), _list(total=1)],
    ids=["other_place", "other_day", "longer_day", "same_list"],
)
def test_wrong_violations_stop(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, shown: Page) -> None:
    """Another place's or day's violations are never taken for this one's."""
    listed = _list(_line("CITED", 2, "Violation(s) 1"), total=1)
    _site(monkeypatch, lambda form: listed if _pressed(form) == "Search" else shown)
    with pytest.raises(WrongPageError):
        STATE.fetch(saver, DAY)


def test_counted_but_missing_violations_stop(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An inspection listed with violations can't pass for a clean one."""
    listed = _list(_line("CITED", 2, "Violation(s) 1"), total=1)
    _site(monkeypatch, lambda form: listed if _pressed(form) == "Search" else _cited("CITED", codes=()))
    with pytest.raises(collect.SourceError, match="shows none"):
        STATE.fetch(saver, DAY)


def test_error_page_asked_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The software's error page is not an empty day."""
    answers = iter([_page("An error occured"), _list(_line("ONE", 2), total=1)])
    _site(monkeypatch, lambda _form: next(answers))
    STATE.fetch(saver, DAY)
    assert [visit.name for visit in STATE.read(saver.folder)] == ["ONE"]


def test_page_that_did_not_turn_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first page again isn't the second."""
    _site(monkeypatch, lambda _form: _list(_line("ONE", 2), total=2))
    with pytest.raises(WrongPageError, match="asked for page 2"):
        STATE.fetch(saver, DAY)


@pytest.mark.parametrize(
    ("passing", "score", "result"),
    [(PASSING, "69", BELOW_PASSING), (PASSING, "70", NO_RESULT), (PASSING, "", NO_RESULT), (0, "69", NO_RESULT)],
    ids=["below_passing", "at_passing", "no_score", "no_limit"],
)
def test_score_below_passing(passing: int, score: str, result: str) -> None:
    """Only a state with a passing score fails anyone by it, and passing the score alone is no pass."""
    search = Search(URL, state_searches.SCORED, passing=passing)
    assert search._result({"Score": score}) == result  # noqa: SLF001


@pytest.mark.parametrize(
    ("name", "rule", "kept"),
    [
        ("INN", "Chlorine/Bromine Levels", False),
        ("INN", "Food storage", True),
        ("INN", "", True),
        ("CITY POOL", "Food storage", True),
        ("CITY POOL", "", False),
        ("CITY POOL CONCESSION", "", True),
    ],
    ids=["pool_rule", "food_rule", "nothing_cited", "food_rule_at_pool", "pool_name", "food_at_pool"],
)
def test_pools_left_out(name: str, rule: str, *, kept: bool) -> None:
    """Seen live in Wyoming: a pool is told by what was cited, or by its name."""
    row, cited = {"Name": name}, [{"Rule": rule}] if rule else []
    assert Search(URL, state_searches.WYOMING, other_rules=POOL_RULES)._is_food(row, cited) == kept  # noqa: SLF001
    assert STATE._is_food(row, cited)  # noqa: SLF001 - a state whose list is all food keeps everything
