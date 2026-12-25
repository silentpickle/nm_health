# Copyright (c) 2026 nm_health contributors
"""Dayton: each day's search, and each made-up Ohio inspection report it names."""

import gzip
import time
import urllib.request
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from email.message import Message
from http.client import HTTPMessage
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, dayton, forms, ohio_form
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError

DAY = date(2026, 3, 2)
LATER = DAY + timedelta(days=dayton.SETTLE_DAYS + 1)
PLACE, INSPECTION = "1234", "54321"
MORE_THAN_A_PAGE = dayton.PAGE_ROWS + 2
BLACK, BLUE, RED = "0 0 0", "0 0 1", "1 0 0"
PAGE_WIDTH, PAGE_HEIGHT = 612, 792
ROW_HIGH = 14
FIRST_PAGE_ITEMS = range(1, 38)
SECOND_PAGE_ITEMS = range(38, 67)
ANSWERS_AT = {"IN": 44, "OUT": 80, "N/A": 116}
COLUMN_EDGES = (26, 63, 127, 181, 535, 566, 582)
RULE = "Surfaces are to be kept clean."
CLEAN = dict.fromkeys(ohio_form.ITEMS, "IN")


@dataclass(frozen=True)
class Cited:
    """One row of the made-up observation table."""

    item: str = "56"
    level: str = "NC"
    note: str = "Observed dust on a shelf."
    rule: str = RULE
    code: str = "3717-1-04.5(D)"
    corrected: bool = False
    repeat: bool = False


@dataclass(frozen=True)
class Made:
    """What a made-up report prints."""

    day: date = DAY
    kind: str = "Standard"
    ticks: dict[int, str] = field(default_factory=lambda: dict(CLEAN))
    rows: Sequence[Cited] = ()
    notes: Sequence[str] = ("Operation satisfactory at time of inspection.",)
    numbers: tuple[str, str] = (INSPECTION, PLACE)
    pages_printed: int = 2
    twice: tuple[int, str] | None = None
    later_name: str = "TEST CAFE"
    joined: bool = False  # the table is headed again after a row, and touches the signature boxes


class Sheet:
    """A page's drawing commands, measured from the top."""

    def __init__(self) -> None:
        """Start blank."""
        self.drawn: list[str] = []

    def box(self, x0: float, top: float, x1: float, bottom: float) -> None:
        """An outlined rectangle."""
        self.drawn.append(f"0 0 0 RG 0.5 w {x0} {PAGE_HEIGHT - bottom} {x1 - x0} {bottom - top} re S")

    def write(self, x: float, top: float, printed: str, colour: str = BLACK) -> None:
        """A line of text whose letters start at top."""
        escaped = printed.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        self.drawn.append(f"BT /F1 6.5 Tf {colour} rg {x} {PAGE_HEIGHT - top - 5.3} Td ({escaped}) Tj ET")

    def labelled(self, x0: float, x1: float, top: float, label: str, value: str) -> None:
        """A form cell with its label over its value."""
        self.box(x0, top, x1, top + 26)
        self.write(x0 + 4, top + 3, label)
        if value:
            self.write(x0 + 8, top + 14, value)


def _pdf(sheets: Sequence[Sheet]) -> bytes:
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(len(sheets)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(sheets)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for number, sheet in enumerate(sheets):
        stream = "\n".join(sheet.drawn)
        media = f"/MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] /Resources << /Font << /F1 3 0 R >> >>"
        objects.append(f"<< /Type /Page /Parent 2 0 R {media} /Contents {5 + 2 * number} 0 R >>")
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


def _checklist(sheet: Sheet, made: Made, items: Iterable[int], top: int) -> int:
    ticked = {*made.ticks.items(), made.twice}
    for item in items:
        for x0, x1 in ((26, 40), (40, 160), (160, 400)):
            sheet.box(x0, top, x1, top + ROW_HIGH)
        sheet.write(30, top + 4, str(item))
        sheet.write(170, top + 4, f"Item {item} title")
        for answer, x in ANSWERS_AT.items():
            sheet.box(x, top + 4, x + 7.2, top + 10.5)
            sheet.write(x + 9, top + 4, answer)
            mark = "X" if (item, answer) in ticked else " "
            sheet.write(x + 1.5, top + 4.5, mark, RED if answer == "OUT" else BLUE)
        top += ROW_HIGH
    return top


def _observations(sheet: Sheet, rows: Sequence[Cited], top: int) -> int:
    sheet.box(COLUMN_EDGES[0], top, COLUMN_EDGES[-1], top + ROW_HIGH)
    sheet.write(200, top + 4, "Observations and Corrective Actions")
    top += ROW_HIGH
    titles = ["Item No.", "Code Section", "Priority Level", "Comment", "COS", "R"]
    lines = [(titles, "", ROW_HIGH)]
    for row in rows:
        marks = ["X" if row.corrected else "", "X" if row.repeat else ""]
        lines.append(([row.item, row.code, row.level, row.rule, *marks], row.note, 2 * ROW_HIGH))
    for cells, note, high in lines:
        for x0, x1, printed in zip(COLUMN_EDGES[:-1], COLUMN_EDGES[1:], cells, strict=True):
            sheet.box(x0, top, x1, top + high)
            sheet.write(x0 + 4, top + 4, printed)
        if note:
            sheet.write(COLUMN_EDGES[3] + 4, top + 4 + ROW_HIGH, note, BLUE)
        top += high
    return top


def report(made: Made | None = None, **changes: Any) -> bytes:  # noqa: ANN401 - fields of Made
    """A two-page report as the county prints it, cut to what the reader looks at."""
    made = made or Made(**changes)
    printed_day = f"{made.day:%m/%d/%Y}"
    first, second = Sheet(), Sheet()
    first.labelled(26, 300, 20, "Name of facility", "TEST CAFE")
    first.labelled(300, 582, 20, "Date", printed_day)
    first.labelled(26, 300, 46, "Address", "1 MAIN ST")
    first.labelled(300, 582, 46, "City/State/Zip Code", "DAYTON OH 45400")
    first.labelled(26, 300, 72, "License Holder", "PAT DOE LLC")
    _checklist(first, made, FIRST_PAGE_ITEMS, 110)
    first.write(540, 770, f"pg 1 of {made.pages_printed}")
    second.labelled(26, 300, 20, "Name of Facility", made.later_name)
    second.labelled(300, 500, 20, "Type of Inspection", made.kind)
    second.labelled(500, 582, 20, "Date", printed_day)
    top = _checklist(second, made, SECOND_PAGE_ITEMS, 60)
    first_rows = made.rows[:1] if made.joined else made.rows
    top = _observations(second, first_rows, top + 8)
    if made.joined:
        top = _observations(second, made.rows[1:], top)
        second.labelled(COLUMN_EDGES[0], COLUMN_EDGES[-1], top, "Person in Charge:", "JANE ROE")
        top += 26
    top += 10
    for note in made.notes:
        second.write(27, top, note, BLUE)
        top += ROW_HIGH
    second.labelled(26, 400, 710, "Person in Charge:", "JANE ROE")
    second.labelled(26, 400, 736, "Environmental Health Specialist:", "Sam Poe (937) 555-0100")
    second.write(150, 770, f"{made.numbers[0]} {made.numbers[1]} 77 Saved {printed_day} 1130")
    second.write(540, 770, f"pg 2 of {made.pages_printed}")
    return _pdf([first, second])


def _row(body: bytes) -> collect.Row:
    return ohio_form.read_report(body, DAY, (INSPECTION, PLACE))


def _marked(*items: int) -> dict[int, str]:
    return CLEAN | dict.fromkeys(items, "OUT")


def test_clean_report_has_no_findings() -> None:
    """A clean inspection reads its place and no violations."""
    assert _row(report()) == {
        "Name": "TEST CAFE",
        "Address": "1 MAIN ST",
        "City": "DAYTON",
        "Zip": "45400",
        "Kind": "Standard",
        "Unmarked": False,
        "Findings": [],
        "Said": [],
    }


def test_violations_read_rule_apart_from_note() -> None:
    """The form's rule and the inspector's words are kept apart, with the level and the marks."""
    rows = [
        Cited(item="56"),
        Cited(item="23", level="C", note="Call 937-555-0100.", corrected=True, repeat=True),
    ]
    first, second = _row(report(ticks=_marked(56, 23), rows=rows))["Findings"]
    assert first == {"Code": "3717-1-04.5(D)", "Text": RULE, "Note": "Observed dust on a shelf.", "Serious": False}
    assert second["Serious"]
    assert "555-0100" not in second["Note"]
    assert second["Note"].endswith("Corrected on site. Repeat violation.")


def test_names_of_people_not_read() -> None:
    """License holder, person in charge and inspector stay in the PDF."""
    read = str(_row(report()))
    for private in ("PAT DOE", "JANE ROE", "Sam Poe", "555-0100"):
        assert private not in read


def test_only_closing_sentences_are_kept() -> None:
    """Of the inspector's notes, only what tells of closing or suspension is saved."""
    notes = ["Ask Jane for receipts. The license was suspended today."]
    assert _row(report(notes=notes))["Said"] == ["The license was suspended today."]


def test_control_point_out_needs_no_row() -> None:
    """The control point, process review and variance items are written up in the notes."""
    assert _row(report(ticks=_marked(*ohio_form.REVIEW_ITEMS)))["Findings"] == []


def test_table_run_together_with_its_neighbours() -> None:
    """Seen live: a table headed again after a row, and drawn against the signature boxes."""
    rows = [Cited(item="56"), Cited(item="23", level="C", note="Raw over ready.")]
    read = _row(report(ticks=_marked(56, 23), rows=rows, joined=True))
    assert [f["Note"] for f in read["Findings"]] == ["Observed dust on a shelf.", "Raw over ready."]
    assert "JANE" not in str(read)


def test_name_cut_short_on_later_pages() -> None:
    """Seen live: the first page has the whole name; another name altogether is refused."""
    assert _row(report(later_name="TEST"))["Name"] == "TEST CAFE"
    with pytest.raises(ohio_form.UnreadableError, match="different values"):
        _row(report(later_name="OTHER"))


def test_attempt_is_not_an_inspection() -> None:
    """Nothing marked and an attempt mentioned."""
    notes = ["Attempted inspection, mobile not operating."]
    assert _row(report(ticks={}, notes=notes)) == {"Attempt": True}


def test_complaint_may_mark_nothing() -> None:
    """A complaint visit can be written up in the notes alone."""
    assert _row(report(ticks={}, kind="Complaint"))["Findings"] == []


@pytest.mark.parametrize(
    ("made", "why"),
    [
        pytest.param(Made(ticks=_marked(56)), "marked out", id="mark_without_row"),
        pytest.param(Made(rows=[Cited()]), "marked out", id="row_without_mark"),
        pytest.param(Made(ticks=_marked(56), rows=[Cited(level="")]), "lacks", id="row_without_level"),
        pytest.param(Made(ticks=_marked(56), rows=[Cited(item="")]), "lacks", id="row_without_item"),
        pytest.param(Made(twice=(5, "OUT")), "two answers", id="two_answers"),
        pytest.param(Made(day=date(2026, 3, 3)), "listed as", id="another_date"),
        pytest.param(Made(numbers=("99999", PLACE)), "footers", id="another_inspection"),
        pytest.param(Made(pages_printed=3), "numbered", id="page_missing"),
    ],
)
def test_report_disagreeing_with_itself_refused(made: Made, why: str) -> None:
    """A report that fails a check is refused, saying why."""
    with pytest.raises(ohio_form.UnreadableError, match=why):
        _row(report(made))


def test_damaged_file_refused() -> None:
    """A PDF that doesn't open is refused."""
    with pytest.raises(ohio_form.UnreadableError, match="opens"):
        _row(b"%PDF-1.4 nothing else")


def _pdf_name(place: int, day: date = DAY) -> str:
    return f"fd{place}{INSPECTION}{day:%Y%m%d}.pdf"


def _results(names: Sequence[str], total: int | None = None, day: date = DAY) -> str:
    rows = "".join(
        f"<dt><a id='{name}'><span class='name col'>TEST CAFE</span><span class='start hidden'>{day}</span>"
        f"<span class='end hidden'>{day}</span></a></dt><dd>x</dd>"
        for name in names
    )
    total = len(names) if total is None else total
    return f"<span class='top-message'>Results: {total}</span><dl class='accordion'>{rows}</dl>"


@dataclass
class Site:
    """The made-up site: each day's places, and each report by name."""

    days: dict[str, list[str]]
    reports: dict[str, bytes | int]
    totals: dict[str, int] = field(default_factory=dict)
    shown: dict[str, date] = field(default_factory=dict)
    asked: list[str] = field(default_factory=list)
    searched: str = ""

    def send(self, url: str, form: bytes | None) -> Page:
        """Answer as the site would."""
        self.asked.append(url.removeprefix(dayton.SITE))
        if url == dayton.FORM_URL:
            return Page(url, b"<p>Search</p>")
        if url == dayton.SEARCH_URL:
            self.searched = parse_qs((form or b"").decode())["from"][0]
            return self._results(url, 0)
        if url.startswith(dayton.RESULTS_URL):
            return self._results(url, int(url.rpartition("/")[2]))
        found = self.reports[url.rpartition("/")[2]]
        if isinstance(found, int):
            raise HTTPError(url, found, "no", Message(), None)
        return Page(url, found)

    def _results(self, url: str, offset: int) -> Page:
        names = self.days.get(self.searched, [])
        shown = self.shown.get(self.searched, date.fromisoformat(self.searched))
        total = self.totals.get(self.searched, len(names))
        return Page(url, _results(names[offset : offset + dayton.PAGE_ROWS], total, shown).encode())


@pytest.fixture
def quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No waits, on a known day; returns the folder for a fetch."""
    monkeypatch.setattr(dayton, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    _today(monkeypatch, DAY)
    return tmp_path / "agency"


def _today(monkeypatch: pytest.MonkeyPatch, day: date) -> None:
    monkeypatch.setattr(dayton, "today_utc", lambda: datetime(day.year, day.month, day.day, tzinfo=UTC))


def _fetch(monkeypatch: pytest.MonkeyPatch, folder: Path, site: Site, since: date = DAY) -> collect.Saver:
    monkeypatch.setattr(forms.Session, "_send", lambda _, url, form: site.send(url, form))
    saver = collect.start(folder, "archiver/1", 1, 0)
    dayton.fetch(saver, since)
    collect.finish(saver, folder)
    return saver


def _one_day(body: bytes | int, name: str = "") -> Site:
    name = name or _pdf_name(int(PLACE))
    return Site(days={DAY.isoformat(): [name]}, reports={name: body})


def test_fetch_saves_rows_not_the_pdf(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A listed report becomes a visit; neither the file nor anyone's name is kept."""
    name = _pdf_name(int(PLACE))
    notes = ["License suspended."]
    _fetch(monkeypatch, quiet, _one_day(report(ticks=_marked(56), rows=[Cited()], notes=notes)))
    kept = b"".join(gzip.decompress(path.read_bytes()) for path in quiet.glob("*.gz"))
    assert b"%PDF" not in kept
    assert b"JANE ROE" not in kept
    (visit,) = dayton.read(quiet)
    assert visit.id == name.removesuffix(".pdf")
    assert visit.place_id == PLACE
    assert visit.date == DAY.isoformat()
    assert visit.result == dayton.NO_RESULT
    assert visit.link == f"{dayton.REPORTS_URL}/2026/03/{name}"
    assert [finding.code for finding in visit.findings] == ["3717-1-04.5(D)", ""]
    assert visit.findings[1].note == "License suspended."


def test_fetch_walks_every_page(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """All the pages of a day's search are read."""
    names = [_pdf_name(1000 + n) for n in range(MORE_THAN_A_PAGE)]
    site = Site(days={DAY.isoformat(): names}, reports=dict.fromkeys(names, 404))
    monkeypatch.setattr(dayton, "MOST_FAILED", MORE_THAN_A_PAGE)
    saver = _fetch(monkeypatch, quiet, site)
    assert f"/find/do_find/{dayton.PAGE_ROWS}" in site.asked
    assert len(saver.failed) == MORE_THAN_A_PAGE


def test_day_with_nothing_found(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No results is a normal answer."""
    _fetch(monkeypatch, quiet, Site(days={}, reports={}))
    assert list(dayton.read(quiet)) == []


def test_count_that_differs_stops(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fewer rows than the site counts is an error."""
    site = _one_day(404)
    site.totals[DAY.isoformat()] = 2
    with pytest.raises(SourceError, match="2"):
        _fetch(monkeypatch, quiet, site)


def test_rows_of_another_day_refused(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page answering another search is asked again, then refused."""
    site = _one_day(404)
    site.shown[DAY.isoformat()] = date(2026, 1, 1)
    with pytest.raises(WrongPageError):
        _fetch(monkeypatch, quiet, site)


def test_report_asked_once_and_old_day_once(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A later fetch asks neither for a settled day's list nor for a report it has."""
    _today(monkeypatch, LATER)
    site = _one_day(report())
    _fetch(monkeypatch, quiet, site)
    site.asked.clear()
    _today(monkeypatch, LATER + timedelta(days=1))
    _fetch(monkeypatch, quiet, site)
    assert not any("ir_pdfs" in url for url in site.asked)
    assert site.asked.count("/find/process/restaurant") == (LATER - DAY).days + 1
    assert len(list(dayton.read(quiet))) == 1


def test_stopped_fetch_continues(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What a stopped fetch saved isn't asked for again."""
    names = [_pdf_name(1001), _pdf_name(1002)]
    site = Site(days={DAY.isoformat(): names}, reports={names[0]: report(numbers=(INSPECTION, "1001")), names[1]: 403})
    with pytest.raises(HTTPError):
        _fetch(monkeypatch, quiet, site)
    site.asked.clear()
    site.reports[names[1]] = report(numbers=(INSPECTION, "1002"))
    _fetch(monkeypatch, quiet, site)
    assert [url.rpartition("/")[2] for url in site.asked if "ir_pdfs" in url] == [names[1]]
    assert "/find/process/restaurant" not in site.asked


def test_failed_reader_is_set_aside_not_fatal(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A report that fails a check is named and counted, and not asked for again."""
    site = _one_day(report(ticks=_marked(56)))
    _fetch(monkeypatch, quiet, site)
    site.asked.clear()
    _fetch(monkeypatch, quiet, site)
    assert not any("ir_pdfs" in url for url in site.asked)
    assert list(dayton.read(quiet)) == []
    assert f"set aside {_pdf_name(int(PLACE))}" in capsys.readouterr().err


def test_unexpected_name_is_set_aside(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A listed file named another way is named and not fetched."""
    _fetch(monkeypatch, quiet, _one_day(404, "other.pdf"))
    assert list(dayton.read(quiet)) == []
    assert "set aside other.pdf" in capsys.readouterr().err


def test_blank_standard_form_says_so(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A standard inspection filed with no box marked is shown, and not as a clean one."""
    _fetch(monkeypatch, quiet, _one_day(report(ticks={})))
    (visit,) = dayton.read(quiet)
    assert [finding.text for finding in visit.findings] == [dayton.UNMARKED]


def test_attempt_is_counted_out(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An attempt yields no visit and is counted aloud."""
    _fetch(monkeypatch, quiet, _one_day(report(ticks={}, notes=["Attempted inspection."])))
    assert list(dayton.read(quiet)) == []
    assert "1 attempt(s)" in capsys.readouterr().err


def test_page_that_is_no_pdf_is_reported(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An error page in a report's place is listed as failed."""
    saver = _fetch(monkeypatch, quiet, _one_day(b"<p>sorry</p>"))
    assert len(saver.failed) == 1


def test_too_many_missing_reports_stops(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A site that gives no reports is not walked to the end."""
    names = [_pdf_name(1000 + n) for n in range(collect.MOST_FAILED + 1)]
    site = Site(days={DAY.isoformat(): names}, reports=dict.fromkeys(names, 500))
    with pytest.raises(SourceError, match="more than"):
        _fetch(monkeypatch, quiet, site)


def test_mostly_unreadable_refused(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """When many reports fail, the form has changed and nothing is loaded."""
    monkeypatch.setattr(dayton, "ENOUGH_TO_JUDGE", 1)
    _fetch(monkeypatch, quiet, _one_day(report(ticks=_marked(56))))
    with pytest.raises(SourceError, match="form changed"):
        list(dayton.read(quiet))


def test_redirect_waits_its_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    """The site's redirect is one more request, so it pauses first."""
    waited: list[float] = []
    monkeypatch.setattr(time, "sleep", waited.append)
    monkeypatch.setattr(urllib.request.HTTPRedirectHandler, "http_error_303", lambda *_: "followed")
    handler = dayton.PausingRedirect()
    request = urllib.request.Request(dayton.SEARCH_URL)  # noqa: S310 - https
    assert handler.http_error_303(request, BytesIO(), 303, "See Other", HTTPMessage()) == "followed"
    assert waited == [dayton.PAUSE_SECONDS]
