# Copyright (c) 2026 nm_health contributors
"""San Bernardino County: the list, the histories, and made-up reports of both forms."""

import gzip
import json
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.error import HTTPError

import pytest

from nm_health.agencies import collect, san_bernardino, san_bernardino_form
from nm_health.agencies.collect import Row, SourceError
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.san_bernardino_form import Expected, UnreadableError, read_report

TODAY = date(2026, 3, 20)
SINCE = date(2026, 3, 1)
DAY = date(2026, 3, 2)
PLACE, PERMIT, SERIAL = "FA0000001", "PR0000001", "DA0000001"
PAGE_WIDTH, PAGE_HEIGHT = 612, 792
# Font, size and colour. F1 is Helvetica; F2 and F3 stand in for the report's Arial and Wingdings2.
PLAIN_BLACK, BAR_TITLE, POINTS, CROSSED = "F1 7 0 0 0", "F2 7 1 1 1", "F1 14 1 0 0", "F3 7 1 0 0"
GLYPHS, GLYPH_WIDTH = 95, 500
ROUTINE = "001 Inspection - Routine"
FOOD = "Public Eating Pl (25-99)"
NOTHING = "00 Not Applicable"


@dataclass(frozen=True)
class Item:
    """One written-up item of a made-up report."""

    number: str = "7"
    title: str = "HOT AND COLD HOLDING"
    points: int = 4
    major: bool = True
    note: str = "Observed warm rice. Call 909-555-0100."
    violation: bool = True


class Sheet:
    """A page's drawing commands, measured from the top."""

    def __init__(self) -> None:
        """Start blank."""
        self.drawn: list[str] = []

    def box(self, x0: float, top: float, width: float, height: float) -> None:
        """An outlined rectangle."""
        self.drawn.append(f"0 0 0 RG 0.5 w {x0} {PAGE_HEIGHT - top - height} {width} {height} re S")

    def bar(self, top: float, printed: str) -> None:
        """A filled title bar with its words in white."""
        self.drawn.append(f"0 0 0 rg 30 {PAGE_HEIGHT - top - 14} 550 14 re f")
        self.write(36, top + 3, printed, BAR_TITLE)

    def write(self, x: float, top: float, printed: str, style: str = PLAIN_BLACK) -> None:
        """A line of text whose letters start at top; the style is a font, size and colour."""
        font, size, colour = style.split(" ", 2)
        escaped = printed.replace("(", "\\(").replace(")", "\\)")
        self.drawn.append(f"BT /{font} {size} Tf {colour} rg {x} {PAGE_HEIGHT - top - int(size)} Td ({escaped}) Tj ET")


def _font(name: str) -> str:
    widths = " ".join([str(GLYPH_WIDTH)] * GLYPHS)
    described = f"<< /Type /FontDescriptor /FontName /{name} /Flags 32 /FontBBox [0 -200 1000 900] >>"
    return (
        f"<< /Type /Font /Subtype /TrueType /BaseFont /{name} /FontDescriptor {described} "
        f"/FirstChar 32 /LastChar 126 /Widths [{widths}] >>"
    )


def _pdf(sheets: Sequence[Sheet]) -> bytes:
    kids = " ".join(f"{6 + 2 * n} 0 R" for n in range(len(sheets)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(sheets)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        _font("AAAAAA+Arial"),
        _font("AAAAAA+Wingdings2"),
    ]
    fonts = "/Font << /F1 3 0 R /F2 4 0 R /F3 5 0 R >>"
    for number, sheet in enumerate(sheets):
        stream = "\n".join(sheet.drawn)
        media = f"/MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] /Resources << {fonts} >>"
        objects.append(f"<< /Type /Page /Parent 2 0 R {media} /Contents {7 + 2 * number} 0 R >>")
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    body, offsets = BytesIO(), []
    body.write(b"%PDF-1.4\n")
    for number, content in enumerate(objects, 1):
        offsets.append(body.tell())
        body.write(f"{number} 0 obj\n{content}\nendobj\n".encode("latin-1"))
    table = body.tell()
    body.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    body.writelines(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
    body.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{table}\n%%EOF".encode())
    return body.getvalue()


def _head(sheet: Sheet, form: str, page: int, *, blank: bool = False) -> None:
    pages = 2
    sheet.write(150, 20, form)
    cells = ("", "Not Specified") if blank else ("3/2/2026", PLACE)
    for x0, width, label, value in ((30, 270, "DATE", cells[0]), (300, 280, "FACILITY ID", cells[1])):
        sheet.box(x0, 40, width, 30)
        sheet.write(x0 + 4, 43, label)
        sheet.write(x0 + 4, 57, value)
    sheet.write(30, 750, "5191")
    sheet.write(200, 750, f"{SERIAL} INSPECTOR JANE ROE")
    sheet.write(500, 750, f"Page {page} of {pages}")


def _write_up(sheet: Sheet, item: Item, top: int, *, scored: bool) -> None:
    number = f"{item.number}." if scored else item.number
    sheet.bar(top, f"{number} {item.title}{' MAJOR' if item.major else ''}")
    if item.points:
        sheet.write(100, top + 24, str(item.points), POINTS)
    sheet.write(200, top + 24, f"Reference Comments: {item.note}")
    sheet.write(32, top + 44, "Violation Description:" if item.violation else "Description:")
    sheet.write(32, top + 56, "Keep food at a safe temperature.")


def _checklist(sheet: Sheet, ticked: Sequence[str]) -> None:
    for row, number in enumerate(("7", "14", "23")):
        top = 110 + 16 * row
        sheet.box(30, top, 250, 16)
        sheet.box(280, top, 40, 16)
        sheet.write(34, top + 4, f"{number}. Checklist title")
        if number in ticked:
            sheet.write(296, top + 4, "X", CROSSED)


def report(
    items: Sequence[Item] = (),
    *,
    scored: bool = True,
    score: int | None = None,
    crossed: Sequence[str] | None = None,
    form: str = "",
) -> bytes:
    """A made-up report: page one with the checklist, then the write-ups."""
    form = form or (san_bernardino_form.SCORED_FORM if scored else san_bernardino_form.VISIT_FORM)
    first, second = Sheet(), Sheet()
    _head(first, form, 1)
    _head(second, form, 2)
    printed = san_bernardino_form.FULL_SCORE - sum(item.points for item in items) if score is None else score
    if scored:
        first.write(30, 90, f"SCORE {printed}")
        _checklist(first, [item.number for item in items] if crossed is None else crossed)
    for slot, item in enumerate(items):
        _write_up(second, item, 90 + 90 * slot, scored=scored)
    return _pdf([first, second])


def expected(score: str = "96.00", day: date = DAY, place: str = PLACE) -> Expected:
    """What the history says of the made-up report."""
    return Expected(SERIAL, day, place, score)


def test_violation_reads_points_note_and_major() -> None:
    """An item gives its number, title, the inspector's words without a phone, and whether it is major."""
    (found,) = read_report(report([Item()]), expected())
    assert found["Code"] == "7"
    assert found["Text"] == "HOT AND COLD HOLDING"
    assert found["Note"].startswith("Observed warm rice.")
    assert "555-0100" not in found["Note"]
    assert found["Serious"]


def test_clean_report_has_no_violations() -> None:
    """Nothing crossed and a full score reads as no violations."""
    assert read_report(report(), expected("100.00")) == []


def test_several_items_add_to_score() -> None:
    """Each item's points are counted against the printed score."""
    items = [Item(), Item("14", "SURFACES CLEAN", 2, major=False)]
    found = read_report(report(items), expected("94.00"))
    assert [row["Code"] for row in found] == ["7", "14"]
    assert [row["Serious"] for row in found] == [True, False]


def test_unscored_visit_counts_only_violations() -> None:
    """On the visit form, a note of what the visit was isn't a violation."""
    items = [
        Item("16K999", "COMPLAINT", 0, major=False, violation=False),
        Item("16C021", "FLOORS", 0, major=False),
    ]
    found = read_report(report(items, scored=False), expected("1 violation"))
    assert [row["Code"] for row in found] == ["16C021"]


def test_reinspection_item_is_not_on_the_checklist() -> None:
    """Seen live: "94. REINSPECTION" takes no points and has no cross; an unknown item with points is refused."""
    again = Item("94", "REINSPECTION", 0, major=False)
    first, second = Sheet(), Sheet()
    for number, sheet in enumerate((first, second), 1):
        _head(sheet, san_bernardino_form.SCORED_FORM, number)
    first.write(30, 90, "SCORE 100")
    _checklist(first, [])
    _write_up(second, again, 90, scored=True)
    second.write(100, 114, "0", POINTS)
    assert [row["Code"] for row in read_report(_pdf([first, second]), expected("100.00"))] == ["94"]
    with pytest.raises(UnreadableError, match="written up"):
        read_report(report([replace(again, points=4)], crossed=[]), expected())


def test_wholesale_form_reads_like_the_visit_form() -> None:
    """Its items have their own codes."""
    body = report([Item("18K140", "HOLDING", 0, major=False)], scored=False, form=san_bernardino_form.VISIT_FORMS[1])
    assert [row["Code"] for row in read_report(body, expected("1 violation"))] == ["18K140"]


@pytest.mark.parametrize("title", san_bernardino_form.OTHER_PROGRAMS)
def test_other_programs_left_out(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], title: str
) -> None:
    """Seen live: a camp's waterslide and a kitchen's building plans, listed under a food place."""
    _fetch(monkeypatch, quiet, _one_place(_inspection(), reports={SERIAL: report(scored=False, form=title)}))
    assert list(san_bernardino.read(quiet)) == []
    assert "1 plan checks and bathing places left out" in capsys.readouterr().err


def test_blank_report_says_so(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen live: the county posted the empty form."""
    sheets = Sheet(), Sheet()
    for number, sheet in enumerate(sheets, 1):
        _head(sheet, san_bernardino_form.SCORED_FORM, number, blank=True)
    _fetch(monkeypatch, quiet, _one_place(_inspection(), reports={SERIAL: _pdf(sheets)}))
    (visit,) = san_bernardino.read(quiet)
    assert [finding.text for finding in visit.findings] == [san_bernardino.BLANK]


@pytest.mark.parametrize(
    ("body", "listed", "why"),
    [
        pytest.param(report([Item()], crossed=[]), expected(), "written up", id="mark_missing"),
        pytest.param(report([Item()], score=90), expected("90.00"), "points add", id="points_disagree"),
        pytest.param(report([Item()]), expected("80.00"), "listed as", id="history_score_differs"),
        pytest.param(report([Item()]), expected("2 violations"), "2 listed", id="count_differs"),
        pytest.param(report([Item()]), expected(day=SINCE), "dated", id="another_day"),
        pytest.param(report([Item()]), expected(place="FA9"), "facility", id="another_place"),
        pytest.param(report([Item(points=0)]), expected(), "lacks its points", id="no_points"),
        pytest.param(report([Item()], scored=False), expected(), "unscored form", id="visit_with_score"),
        pytest.param(b"%PDF-1.4 nothing else", expected(), "opens", id="damaged"),
    ],
)
def test_report_disagreeing_with_history_refused(body: bytes, listed: Expected, why: str) -> None:
    """A report that fails a check is refused, saying why."""
    with pytest.raises(UnreadableError, match=why):
        read_report(body, listed)


# ---------- The site ----------


def _inspection(serial: str = SERIAL, **changed: str) -> Row:
    row = {
        "InspectionDate": "03/02/2026",
        "SerialNumber": serial,
        "Service": ROUTINE,
        "Result": NOTHING,
        "Action": NOTHING,
        "Score": "96.00",
        "Report": "3/3/2026",
        "RecordID": PERMIT,
    }
    return row | changed


def _history(rows: Sequence[Row], permits: dict[str, str] | None = None, place: str = PLACE) -> Row:
    permits = permits or {PERMIT: FOOD}
    columns = {key: "|".join(row[key] for row in rows) for key in san_bernardino.HISTORY_COLUMNS}
    return columns | {
        "FacilityID": place,
        "FacilityName": "TEST\\'S CAFE",
        "Address": "1  MAIN ST",
        "City": "TESTVILLE",
        "Zip": "92400",
        "AllPE": "|".join(permits),
        "AllPEDesc": "|".join(permits.values()),
    }


def _listed(places: Sequence[tuple[str, str]], total: int, page: int) -> str:
    rows = "".join(
        f"<div class='row' onclick='ViewFacInfo(\"{place}\")'><div><span class='boldText'>Inspection:</span> {day}</div>"
        "<div><span class='boldText'>Score:</span> <a>96</a></div></div>"
        for place, day in places
    )
    return f"{rows}|{page}|{total}|inspection desc|"


class Site:
    """Answers the list, the histories and the reports."""

    def __init__(
        self,
        histories: dict[str, Row],
        reports: dict[str, bytes | int] | None = None,
        pages: Sequence[str] | None = None,
        permits: dict[str, Row] | None = None,
    ) -> None:
        """Hold what each address gives; by default one list page naming every history."""
        self.histories = histories
        self.reports = reports or {}
        self.pages = pages or [_listed([(place, "3/2/2026") for place in histories], len(histories), 1)]
        self.permits = permits or {}
        self.asked: list[str] = []

    def answer(self, url: str, question: bytes | None) -> bytes:
        """The bytes the address gives, noting that it was asked."""
        self.asked.append(url)
        if question is None:
            serial = url.rsplit("/", 1)[1].removesuffix(".pdf")
            body = self.reports[serial]
            if isinstance(body, int):
                raise HTTPError(url, body, "no", None, None)  # type: ignore[arg-type]
            return body
        model = json.loads(question)["mdl"]
        found: Any
        if url == san_bernardino.LIST_URL:
            found = self.pages[model["Page"] - 1]
        elif url == san_bernardino.SUMMARY_URL:
            found = self.histories[model["FacilityID"]]
        else:
            found = self.permits[model["RecordID"]]
        return json.dumps({"d": found}).encode()


@pytest.fixture
def quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No waits, on a known day; returns the folder for a fetch."""
    monkeypatch.setattr(san_bernardino, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(san_bernardino, "today_utc", lambda: datetime(2026, TODAY.month, TODAY.day, tzinfo=UTC))
    return tmp_path / "agency"


def _fetch(monkeypatch: pytest.MonkeyPatch, folder: Path, site: Site) -> None:
    def download(url: str, _agent: str, _timeout: int, _trust: object = None, question: bytes | None = None) -> bytes:
        return site.answer(url, question)

    monkeypatch.setattr(san_bernardino, "download", download)
    saver = collect.start(folder, "archiver/1", 1, 0)
    san_bernardino.fetch(saver, SINCE)
    collect.finish(saver, folder)


def _one_place(*rows: Row, reports: dict[str, bytes | int] | None = None) -> Site:
    return Site({PLACE: _history(rows)}, reports or {SERIAL: report([Item()])})


def test_fetch_saves_rows_not_the_pdf(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An inspection becomes a visit with its violations; no file or name of a person is kept."""
    _fetch(monkeypatch, quiet, _one_place(_inspection()))
    kept = b"".join(gzip.decompress(path.read_bytes()) for path in quiet.glob("*.gz"))
    assert b"%PDF" not in kept
    assert b"JANE ROE" not in kept
    assert b"555-0100" not in kept
    (visit,) = san_bernardino.read(quiet)
    assert (visit.id, visit.place_id, visit.date) == (SERIAL, PLACE, DAY.isoformat())
    assert (visit.name, visit.address, visit.result) == ("TEST'S CAFE", "1 MAIN ST", "A")
    assert (visit.score, visit.kind) == ("96", "Inspection - Routine")
    assert [finding.code for finding in visit.findings] == ["7"]
    assert visit.link == f"{san_bernardino.REPORTS_URL}/{SERIAL}.pdf"


def test_second_fetch_asks_only_the_list(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What is saved isn't asked for again."""
    site = _one_place(_inspection())
    _fetch(monkeypatch, quiet, site)
    site.asked.clear()
    _fetch(monkeypatch, quiet, site)
    assert site.asked == []


def test_list_pages_stop_at_old_rows(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pages are read until one reaches past the window."""
    monkeypatch.setattr(san_bernardino, "PAGE_ROWS", 2)
    pages = [
        _listed([("FA1", "3/5/2026"), ("FA2", "3/4/2026")], 9, 1),
        _listed([("FA3", "3/2/2026"), ("FA4", "2/1/2026")], 9, 2),
    ]
    histories = {place: _history([_inspection(place, Report="")], place=place) for place in ("FA1", "FA2", "FA3")}
    site = Site(histories, pages=pages)
    _fetch(monkeypatch, quiet, site)
    assert site.asked.count(san_bernardino.LIST_URL) == len(pages)
    assert site.asked.count(san_bernardino.SUMMARY_URL) == len(histories)


def test_nothing_listed_gives_no_visits(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty list is a normal answer."""
    _fetch(monkeypatch, quiet, Site({}, pages=[_listed([], 0, 1)]))
    assert list(san_bernardino.read(quiet)) == []


@pytest.mark.parametrize(
    ("page", "error", "why"),
    [
        pytest.param(_listed([(PLACE, "3/2/2026")], 2, 1), SourceError, "site says", id="rows_missing"),
        pytest.param(_listed([(PLACE, "3/2/2026")], 1, 2), WrongPageError, "was shown", id="another_page"),
    ],
)
def test_bad_list_page_stops_fetch(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, page: str, error: type[Exception], why: str
) -> None:
    """A list page that doesn't hold what it says stops the fetch."""
    with pytest.raises(error, match=why):
        _fetch(monkeypatch, quiet, Site({}, pages=[page]))


def test_another_places_history_is_refused(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A history of another place is not saved."""
    site = Site({PLACE: _history([_inspection()], place="FA9")})
    with pytest.raises(WrongPageError, match="another place"):
        _fetch(monkeypatch, quiet, site)


def test_uneven_history_stops_fetch(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The side-by-side lists must be of one length."""
    history = _history([_inspection()]) | {"Score": "96.00|90.00"}
    with pytest.raises(SourceError, match="differ in length"):
        _fetch(monkeypatch, quiet, Site({PLACE: history}))


def test_other_food_permit_asked_and_pool_left(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A second food permit is read by itself; a pool permit is neither asked nor kept."""
    permits = {PERMIT: FOOD, "PR2": "Convenience Store (2500-Up)", "PR3": "Public Pool - Initial Pool"}
    pool = _inspection("DA3", RecordID="PR3")
    second = _inspection("DA2", RecordID="PR2", Score="0 violations")
    site = Site(
        {PLACE: _history([pool], permits)},
        {SERIAL: report([Item()])},
        permits={PERMIT: _history([_inspection()]), "PR2": _history([second])},
    )
    _fetch(monkeypatch, quiet, site)
    visits = {visit.id: visit for visit in san_bernardino.read(quiet)}
    assert set(visits) == {SERIAL, "DA2"}
    assert (visits["DA2"].result, visits["DA2"].findings) == (san_bernardino.NO_RESULT, ())


@pytest.mark.parametrize(
    ("action", "score", "result"),
    [
        pytest.param(san_bernardino.CLOSED_BY, "0 violations", san_bernardino.CLOSED_BY, id="closed"),
        pytest.param(san_bernardino.REOPENED_BY, "0 violations", san_bernardino.REOPENED_BY, id="reopened"),
        pytest.param(NOTHING, "90.00", "A", id="lowest_a"),
        pytest.param(NOTHING, "89.00", "B", id="highest_b"),
        pytest.param(NOTHING, "80.00", "B", id="lowest_b"),
        pytest.param(NOTHING, "70.00", "C", id="lowest_c"),
        pytest.param(NOTHING, "69.00", san_bernardino.BELOW_C, id="below_c"),
        pytest.param(NOTHING, "2 violations", san_bernardino.NO_RESULT, id="unscored"),
    ],
)
def test_result_from_action_then_score(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, action: str, score: str, result: str
) -> None:
    """A closure or reopening is the county's action; otherwise the score gives the grade."""
    row = _inspection(Action=action, Score=score, Report="")
    _fetch(monkeypatch, quiet, _one_place(row))
    (visit,) = san_bernardino.read(quiet)
    assert visit.result == result
    assert result.casefold() in san_bernardino.AGENCY.statuses


@pytest.mark.parametrize(
    ("action", "title", "result"),
    [
        pytest.param(NOTHING, "PERMIT SUSPENSION", san_bernardino.SUSPENDED, id="only the report says"),
        pytest.param(NOTHING, "Permit - Suspension CRITICAL", san_bernardino.SUSPENDED, id="visit form's title"),
        pytest.param(san_bernardino.CLOSED_BY, "PERMIT SUSPENSION", san_bernardino.CLOSED_BY, id="both say"),
        pytest.param(NOTHING, "PERMITS AVAILABLE", "A", id="another item"),
    ],
)
def test_suspension_item_closes(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, action: str, title: str, result: str
) -> None:
    """A report that suspends the permit closes the place, even when the list's action doesn't say so."""
    _fetch(monkeypatch, quiet, _one_place(_inspection(Action=action, Score="96.00", Report="")))
    item = {"Text": title, "Code": "54", "Note": "Suspended this date.", "Serious": True}
    (visit,) = [
        san_bernardino._visit(row, {"Findings": [item]})  # noqa: SLF001 - the report's PDF isn't what is tested
        for row in collect.saved_rows(quiet, san_bernardino.HISTORY)
    ]
    assert visit.result == result


def test_closing_and_reopening_come_last_on_their_day(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever order the county lists one day's visits in, a routine score never hides a closing or reopening."""
    actions = {"DA1": san_bernardino.REOPENED_BY, "DA2": san_bernardino.CLOSED_BY, "DA3": NOTHING}
    rows = [_inspection(serial, Action=action, Report="") for serial, action in actions.items()]
    _fetch(monkeypatch, quiet, Site({PLACE: _history(rows)}))
    visits = sorted(san_bernardino.read(quiet), key=lambda visit: (visit.date, visit.order))
    assert [visit.id for visit in visits] == ["DA3", "DA2", "DA1"]


def test_unposted_report_says_so_and_is_asked_again(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a report the inspection doesn't look clean, and the history is asked for another day."""
    site = _one_place(_inspection(Report=""))
    _fetch(monkeypatch, quiet, site)
    (visit,) = san_bernardino.read(quiet)
    assert [finding.text for finding in visit.findings] == [san_bernardino.NOT_POSTED]
    assert visit.link == f"{san_bernardino.SITE}/Facility/{PLACE}"
    monkeypatch.setattr(san_bernardino, "today_utc", lambda: datetime(2026, 3, 21, tzinfo=UTC))
    monkeypatch.setattr("nm_health.agencies.forms.today_utc", lambda: datetime(2026, 3, 21, tzinfo=UTC))
    site.asked.clear()
    _fetch(monkeypatch, quiet, site)
    assert san_bernardino.SUMMARY_URL in site.asked


def test_attempted_visit_is_counted_out(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An attempt isn't an inspection and its report isn't asked for."""
    site = _one_place(_inspection(Service="008 Inspection -  Attempted"))
    _fetch(monkeypatch, quiet, site)
    assert list(san_bernardino.read(quiet)) == []
    assert "1 attempted" in capsys.readouterr().err
    assert not any(url.endswith(".pdf") for url in site.asked)


def test_unreadable_report_is_set_aside_by_name(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A report that disagrees is named, and its inspection says the violations weren't read."""
    _fetch(monkeypatch, quiet, _one_place(_inspection(Score="50.00")))
    (visit,) = san_bernardino.read(quiet)
    assert [finding.text for finding in visit.findings] == [san_bernardino.NOT_READ]
    assert f"set aside {SERIAL}" in capsys.readouterr().err


def test_missing_report_file_is_noted(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report the site doesn't have leaves the inspection with a note."""
    _fetch(monkeypatch, quiet, _one_place(_inspection(), reports={SERIAL: 404}))
    (visit,) = san_bernardino.read(quiet)
    assert [finding.text for finding in visit.findings] == [san_bernardino.NOT_READ]


def test_many_unreadable_reports_stop_read(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Too many set aside means the form changed."""
    monkeypatch.setattr(san_bernardino, "ENOUGH_TO_JUDGE", 1)
    _fetch(monkeypatch, quiet, _one_place(_inspection(Score="50.00")))
    with pytest.raises(SourceError, match="form changed"):
        list(san_bernardino.read(quiet))
