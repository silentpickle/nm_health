# Copyright (c) 2026 nm_health contributors
"""CDP's shared sites: reading their pages, pressing their buttons, and what each county's download asks for."""

import json
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from urllib.parse import parse_qs

import lxml.html
import pytest

from nm_health.agencies import cdp, cdp_counties, collect, kentucky, north_carolina, salt_lake_county
from nm_health.agencies.cdp import Page, Session
from nm_health.agencies.forms import WrongPageError, lines

SINCE, TODAY = date(2026, 1, 15), datetime(2026, 3, 2, tzinfo=UTC)
TOTAL, PAGES = 1234, 13
Form = dict[str, list[str]]


def page(rows: str = "", total: int = 0, pages: int = 1, url: str = "https://example.test/list?COUNTY=7") -> Page:
    """A page as the site builds it: one form around a pager and a table."""
    pager = f'<span id="p__TotalItems">{total:,}</span><span id="p__TotalPages">{pages}</span>'
    form = f'<form><input type="hidden" name="__VIEWSTATE" value="seen"/>{pager}<table>{rows}</table></form>'
    return Page(url, f"<html><body>{form}</body></html>".encode())


def cells(*contents: str) -> str:
    """One table row."""
    return "<tr>" + "".join(f"<td>{content}</td>" for content in contents) + "</tr>"


def link(name: str) -> str:
    """A button as the site draws it."""
    return f"""<a href="javascript:__doPostBack('ctl00$PageContent${name}','')">Look</a>"""


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day."""
    for module in (cdp_counties, kentucky, north_carolina):
        monkeypatch.setattr(module, "today_utc", lambda: TODAY)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    return collect.start(tmp_path / "agency", "test", 1, 0)


def site(monkeypatch: pytest.MonkeyPatch, reply: Callable[[str, Form], Page]) -> list[Form]:
    """Answer every request with reply(what was pressed, the form); returns the forms sent."""
    sent: list[Form] = []

    def send(_session: Session, _url: str, form: bytes | None) -> Page:
        filled = parse_qs((form or b"").decode())
        sent.append(filled)
        pictures = [name.removesuffix(".x") for name in filled if name.endswith(".x")]
        pressed = filled.get("__EVENTTARGET", pictures or ["open"])[0]
        return reply(pressed.removeprefix(cdp.CONTENT), filled)

    monkeypatch.setattr(Session, "_send", send)
    return sent


def saved(saver: collect.Saver, name: str) -> list[collect.Row]:
    """The rows saved under this name."""
    return list(collect.saved_rows(saver.folder, name))


def test_control_characters_dropped() -> None:
    """An invisible control character in a note, raw or written as a reference, doesn't stop the reading."""
    cell = lxml.html.fragment_fromstring("<div>Clean<br>the\x0bhood.&#7; Now<br>and \x02again</div>")
    assert lines(cell) == ["Clean", "the hood. Now", "and again"]


def test_page_reads_table_under_wide_heading() -> None:
    """A heading over two columns names the last of them, and lines in a cell stay apart."""
    head = '<tr><td colspan="2">View</td><td>Number<br/>Name</td></tr>'
    [row] = page(head + cells("", link("Go$_Button"), "12<br/> THE  DINER ")).table("View")
    assert cdp.button(row["View"]) == "Go$_Button"
    assert lines(row["Number Name"]) == ["12", "THE DINER"]


def test_page_without_table_has_no_rows() -> None:
    """An empty list has no headings to find."""
    assert list(page().table("View")) == []


def test_pager_counts_are_numbers() -> None:
    """The pager prints thousands with a comma."""
    listed = page(total=TOTAL, pages=PAGES)
    assert (listed.total, listed.pages) == (TOTAL, PAGES)


def test_press_sends_whole_form(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The site needs back what it sent, with what was typed and which button was pressed."""
    sent = site(monkeypatch, lambda _pressed, _form: page())
    Session(saver).press(page(), "Find$_Button", {"From": "1/1/2026"})
    expected = {"From": ["1/1/2026"], "__EVENTTARGET": ["Find$_Button"]}
    assert sent == [
        {
            "__VIEWSTATE": ["seen"],
            cdp.CONTENT + "From": expected["From"],
            "__EVENTTARGET": [cdp.CONTENT + "Find$_Button"],
        }
    ]


def test_dropped_session_pressed_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The site drops a session and shows the search page of a new one: the button is pressed again, twice if need be."""
    asked: list[str] = []
    alive = iter(["one", "two", "three", "three", "three"])  # the first press finds session one gone, the next two

    def send(_session: Session, url: str, _form: bytes | None) -> Page:
        asked.append(url)
        return page(url=f"https://example.test/(S({next(alive)}))/list")

    monkeypatch.setattr(Session, "_send", send)
    session = Session(saver)
    old = session.open("list")
    session.press(old, "Look$_Button")
    session.press(old, "Look$_Button")
    named = [url.partition("(S(")[2][: len("one")] for url in asked]
    assert named == ["", "one", "two", "thr", "thr"]


def test_wrong_page_asked_again(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page without the place's name is asked for again, not taken as the place's."""
    shown = iter([page(), page(cells("Name", "DINER"))])
    sent = site(monkeypatch, lambda _pressed, _form: next(shown))
    found = Session(saver).press_for(page(), "Look$_Button", "Name", "DINER")
    assert found.facts() == {"Name": "DINER"}
    assert len(sent) == len(["wrong", "right"])


CAROLINA_FILE = (
    "Inspection Date,Grade,Final Score,Inspector ID,Premises Name,Premise Address 1,Premise Address 2,Premise City,"
    "Premise State,Premise ZIP,State ID#,Establishment Type,\n"
    "2/3/2026,{grade},{score},999,THE DINER,1 MAIN ST,,DURHAM,NC,27701,3032010001,1 - Restaurant,\n"
)


def _carolina(monkeypatch: pytest.MonkeyPatch, total: int, grade: str = "A", score: str = "95") -> None:
    monkeypatch.setattr(north_carolina, "COUNTIES", (32,))
    file = Page("https://example.test/file", CAROLINA_FILE.format(grade=grade, score=score).encode("utf-8-sig"))
    site(monkeypatch, lambda pressed, _form: file if pressed == "CSVButton1" else page(total=total))


def test_carolina_keeps_no_inspector(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The inspector's number is dropped before anything is saved."""
    _carolina(monkeypatch, total=1)
    north_carolina.fetch(saver, SINCE)
    assert "999" not in json.dumps(saved(saver, north_carolina.FILE))


def test_carolina_short_file_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A file with fewer rows than the page counts isn't saved."""
    _carolina(monkeypatch, total=2)
    with pytest.raises(collect.SourceError, match="got 1 rows"):
        north_carolina.fetch(saver, SINCE)


@pytest.mark.parametrize(
    ("grade", "score", "result"),
    [
        ("C", "70", "C"),
        ("C", "69.5", north_carolina.BELOW_C),
        ("", "69.5", north_carolina.BELOW_C),
        ("", "", "No grade given"),
    ],
)
def test_carolina_below_c(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, grade: str, score: str, result: str
) -> None:
    """Below 70 is worse than a C whatever the letter says; 70 is still a C."""
    _carolina(monkeypatch, 1, grade, score)
    north_carolina.fetch(saver, SINCE)
    [visit] = north_carolina.read(saver.folder)
    assert visit.result == result


KENTUCKY_HEAD = cells(
    "NAME",
    "ADDRESS",
    "CITY",
    "LAST INSPECTION DATE",
    "LAST INSPECTION SCORE/GRADE",
    "FOLLOW-UP DATE",
    "FOLLOW-UP SCORE/GRADE",
)


def _popup(name: str, score: int) -> str:
    return f"""<a onmouseover="show('{name}', '<ul><li>Food stored covered</li><li>Food at the owner\\'s</li></ul>', true);">{score}</a>"""


@pytest.mark.parametrize("name", ["DINER", 'DINER "EAT"'])
def test_kentucky_popup_read(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    """The violations come out of the pop-up, also when quotation marks in the name spill it into the cell."""
    monkeypatch.setattr(kentucky, "COUNTIES", (7,))
    score = 88
    listed = page(KENTUCKY_HEAD + cells("DINER", "1 MAIN", "COVE", "2/3/2026", _popup(name, score), "", ""), total=1)
    site(monkeypatch, lambda _pressed, _form: listed)
    kentucky.fetch(saver, SINCE)
    [visit] = kentucky.read(saver.folder)
    assert (visit.score, visit.result) == (str(score), kentucky.HIGH)
    assert [finding.text for finding in visit.findings] == ["Food stored covered", "Food at the owner's"]


@pytest.mark.parametrize(
    ("score", "result"),
    [
        ("85", kentucky.HIGH),
        ("84", kentucky.MIDDLE),
        ("70", kentucky.MIDDLE),
        ("69", kentucky.LOW),
        ("97/C", "Grade C"),
        ("84/B", "Grade B"),
        ("62/C", kentucky.LOW),
        ("92/A", kentucky.HIGH),
        ("", kentucky.NO_SCORE),
    ],
)
def test_kentucky_score_bands(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, score: str, result: str) -> None:
    """The rule's own limits, on each side; a county's letter counts when it is worse than the score."""
    monkeypatch.setattr(kentucky, "COUNTIES", (7,))
    row = cells("DINER", "1 MAIN", "COVE", "2/3/2026", score, "", "")
    site(monkeypatch, lambda _pressed, _form: page(KENTUCKY_HEAD + row, total=1))
    kentucky.fetch(saver, SINCE)
    assert [visit.result for visit in kentucky.read(saver.folder)] == [result]


@pytest.mark.parametrize(
    ("name", "cited", "kept"),
    [
        ("INN", ["Beds, mattress, box spring, clean, adequate, good repair"], False),
        ("INN", ["Food stored covered"], True),
        ("INN", [], True),
        ("RED INK TATTOO", [], False),
        ("INN - POOL", [], False),
        ("PARK POOL", ["Food stored covered"], True),
        ("POOL SNACK BAR", [], True),
    ],
)
def test_kentucky_other_programs_left_out(name: str, cited: list[str], *, kept: bool) -> None:
    """The items cited tell which form it was; a name counts only when nothing was cited."""
    row = {"NAME": name, "LAST INSPECTION CITED": [], "FOLLOW-UP CITED": cited}
    assert kentucky._is_food(row) == kept  # noqa: SLF001


def test_kentucky_reworded_form_stops() -> None:
    """If most citations stop matching the food form, nothing is quietly dropped."""
    row = {"NAME": "DINER", "LAST INSPECTION CITED": ["Food kept covered"], "FOLLOW-UP CITED": []}
    kentucky._expect_mostly_food([row] * (kentucky.ENOUGH_TO_JUDGE - 1))  # noqa: SLF001 - too few to judge
    with pytest.raises(collect.SourceError, match="form changed"):
        kentucky._expect_mostly_food([row] * kentucky.ENOUGH_TO_JUDGE)  # noqa: SLF001


def test_kentucky_same_name_stays_two_places(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A school and its kitchen are listed under one name and address."""
    monkeypatch.setattr(kentucky, "COUNTIES", (7,))
    rows = [cells("SCHOOL", "1 MAIN", "COVE", "2/3/2026", score, "", "") for score in ("100", "80")]
    site(monkeypatch, lambda _pressed, _form: page(KENTUCKY_HEAD + "".join(rows), total=len(rows)))
    kentucky.fetch(saver, SINCE)
    assert [visit.place_id for visit in kentucky.read(saver.folder)] == ["school-1-main-cove", "school-1-main-cove-2"]


COUNTY = cdp_counties.County("key")
COUNTY_HEAD = cells(
    "View Inspections",
    *(cdp_counties.ON, cdp_counties.PLACE, cdp_counties.ADDRESS),
    cdp_counties.KINDS,
    *cdp_counties.COUNTED,
)


def _county_row(button_name: str, number: str, counts: tuple[str, str, str]) -> str:
    place, address = f"{number}<br/>DINER", "1 MAIN<br/>ALTON IL 62002"
    return cells(link(button_name), "2/3/2026", place, address, "Routine<br/>Bar", *counts)


COUNTY_HEADINGS = ("Violation Code", "Description", "Comments")
SANGAMON_HEADINGS = ("Violation Code Number", "Inspection Item Description", "Comments")


def _county_site(
    monkeypatch: pytest.MonkeyPatch, shown_day: str, headings: tuple[str, ...] = COUNTY_HEADINGS
) -> list[Form]:
    listed = page(
        COUNTY_HEAD + _county_row("Clean", "1", ("", "", "")) + _county_row("Cited", "2", ("", "1", "")), total=2
    )
    cited = cells(cdp_counties.ON, shown_day) + cells(*headings) + cells("2", "Manager", "None there")

    def reply(pressed: str, form: Form) -> Page:
        if pressed in {"Clean", "Cited"}:
            return page(cited, url="https://example.test/inspection?2")
        start = form.get(f"{cdp.CONTENT}INSPECTION_DATEFromFilter", [""])[0]
        return page() if pressed.startswith("SearchButton1") and start != "02/01/2026" else listed

    return site(monkeypatch, reply)


@pytest.mark.parametrize("headings", [COUNTY_HEADINGS, SANGAMON_HEADINGS], ids=["most_counties", "sangamon_county"])
def test_county_asks_only_for_cited(
    saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, headings: tuple[str, ...]
) -> None:
    """An inspection with nothing counted isn't opened; the other's violations and address are kept."""
    sent = _county_site(monkeypatch, "2/3/2026", headings)
    COUNTY.fetch(saver, SINCE)
    pressed = [form["__EVENTTARGET"][0].removeprefix(cdp.CONTENT) for form in sent if "__EVENTTARGET" in form]
    assert "Clean" not in pressed
    clean, cited = COUNTY.read(saver.folder)
    assert clean.findings == ()
    assert [(f.text, f.note, f.serious) for f in cited.findings] == [("Manager", "None there", True)]
    assert cited.link == "https://example.test/inspection?2"


def test_county_wrong_inspection_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A button that shows another day's inspection ends the fetch."""
    _county_site(monkeypatch, "2/4/2026")
    with pytest.raises(WrongPageError, match="was shown '2/4/2026'"):
        COUNTY.fetch(saver, SINCE)


def test_county_missing_violations_stop(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page without the violations the county counted ends the fetch, so a changed page can't pass for a clean one."""
    _county_site(monkeypatch, "2/3/2026", ("Item", "Text", "Note"))
    with pytest.raises(collect.SourceError, match="none were found"):
        COUNTY.fetch(saver, SINCE)


def test_county_asks_month_by_month(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every day from the first to today falls in one search."""
    sent = _county_site(monkeypatch, "2/3/2026")
    COUNTY.fetch(saver, SINCE)
    ends = [f"{cdp.CONTENT}INSPECTION_DATE{end}Filter" for end in ("From", "To")]
    asked = [tuple(form[end][0] for end in ends) for form in sent if ends[0] in form]
    assert asked == [("01/15/2026", "01/31/2026"), ("02/01/2026", "02/28/2026"), ("03/01/2026", "03/02/2026")]


@pytest.mark.parametrize(
    ("printed", "city", "zip_code"),
    [
        ("ST LOUIS IL 62002", "ST LOUIS", "62002"),
        ("IL", "", ""),
        ("DIXON IL", "DIXON", ""),
        ("DIXON 61021", "DIXON", "61021"),
        ("", "", ""),
    ],
)
def test_county_town_split(printed: str, city: str, zip_code: str) -> None:
    """The line under the street, whole or with parts missing."""
    assert cdp_counties.split_town(printed) == (city, zip_code)


LAKE_LIST = cells("Click to See Inspections", "Establishment Name", "Address", "City")
LAKE_HISTORY = "".join(
    [
        *(
            cells(*fact)
            for fact in (("Name", "DINER"), ("Phone", "(801) 555-0100"), ("City/State/ZIP", "SANDY, UT 84070"))
        ),
        cells("", "Date", "Inspection Type", "Score", "Critical Violations", "Non-Critical Violations"),
        cells(link("New"), "1/15/2026", "01 - Routine", "5", "", "5"),
        cells(link("Old"), "1/14/2026", "01 - Routine", "3", "3", ""),
    ]
)
LAKE_CITED = cells("Inspection Date", "1/15/2026") + "".join(
    [
        cells("Code", "Observed Violations", "Points", "Critical", "Occurrences", "COS", "PHR"),
        cells("4.4.53", "Too small.", "", "No", "1", "No", "Drainboards"),
    ]
)


def _lake_site(monkeypatch: pytest.MonkeyPatch) -> list[Form]:
    menu = "<tr><td><select><option value='F'>Food Service</option></select></td></tr>"
    closed = cells("Establishment Name", "Address", "Date Closed", "Date Reopened")
    closed += cells("DINER", "1 MAIN", "2/1/2026", "2/3/2026") + cells("A POOL", "2 MAIN", "2/1/2026", "")
    shown = {
        "Closedbut$_Button": page(closed),
        "Place": page(LAKE_HISTORY),
        "New": page(LAKE_CITED),
        "open": page(menu),
    }
    listed = page(LAKE_LIST + cells(link("Place"), "DINER", "1 MAIN", "SANDY"), total=1)
    return site(monkeypatch, lambda pressed, _form: shown.get(pressed, listed))


def test_salt_lake_keeps_window_and_no_phone(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first day of the window counts, the day before isn't opened, and the phone number isn't saved."""
    _lake_site(monkeypatch)
    salt_lake_county.fetch(saver, SINCE)
    [place] = saved(saver, salt_lake_county.PLACES)
    assert [inspection["Date"] for inspection in place["Visits"]] == ["1/15/2026"]
    assert "555-0100" not in json.dumps(place)


def test_salt_lake_closures_of_food_places(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place that closed and reopened has both; the pool on the same list is left out."""
    _lake_site(monkeypatch)
    salt_lake_county.fetch(saver, SINCE)
    found = [(visit.name, visit.date, visit.result) for visit in salt_lake_county.read(saver.folder)]
    assert found == [
        ("DINER", "2026-01-15", salt_lake_county.NO_RESULT),
        ("DINER", "2026-02-01", salt_lake_county.SHUT),
        ("DINER", "2026-02-03", salt_lake_county.REOPENED),
    ]


@pytest.mark.parametrize(
    ("code", "note", "result"),
    [
        ("7.4.4 (ii)", "Live cockroaches on the dish machine.", salt_lake_county.SUSPENDED),
        ("7.4.4 (i)", "This permit has been suspended due to a leak.", salt_lake_county.SUSPENDED),
        ("7.4.4 (i)", "Process suspension for sous vide.", salt_lake_county.NO_RESULT),
        ("4.4.101", "The permit suspension notice was posted.", salt_lake_county.NO_RESULT),
    ],
    ids=["rule_cited", "note_says", "one_process", "another_rule"],
)
def test_salt_lake_suspended_permit(saver: collect.Saver, code: str, note: str, result: str) -> None:
    """A report closes the place when it cites the rule for suspending a permit, or says so under the one beside it."""
    counted = {salt_lake_county.CRITICAL: "1", salt_lake_county.OTHER: ""}
    visit = {"Date": "3/2/2026", "Inspection Type": "01 - Routine", "Score": "9", **counted}
    place = {
        "Establishment Name": "DINER",
        "Address": "1 MAIN ST",
        "City": "SANDY",
        "City/State/ZIP": "SANDY, UT 84070",
    }
    cited = {"PHR": "A rule*", "Code": f"{code}*", "Observed Violations": note, "Critical": "Yes"}
    key = "2026-03-02-diner-1-main-st-01-routine-9-1"
    rows = {
        salt_lake_county.PLACES: [{**place, "Visits": [visit]}],
        salt_lake_county.CITED: [{**cited, "Key": key}],
        salt_lake_county.CLOSURES: [],
    }
    for name, saved_as in rows.items():
        saver.keep(json.dumps(saved_as).encode(), f"{name}-all.json", "https://example.test")
    [read] = salt_lake_county.read(saver.folder)
    assert (read.id, read.result) == (key, result)
