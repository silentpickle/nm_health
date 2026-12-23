# Copyright (c) 2026 nm_health contributors
"""One odd row costs its own place, never the week, and is always named: in the report, on the page, in the alert."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from nm_health.commands import _list_unreadable
from nm_health.ingest.crosscheck import disagreement
from nm_health.ingest.parser import InspectionReportParser, refuse_mostly_doubtful, unlisted
from nm_health.ingest.summary import SummaryLayoutError, SummaryReading, read_summary
from nm_health.model import SetAside
from nm_health.rebuild import Rebuilt, read_report
from nm_health.site_html import site_data
from nm_health.site_pages import MONTH_RANGE, WEEK_RANGE, place_page, range_page
from tests.test_archive import make_settings
from tests.test_viewmodel import CLOSED, report, visit

REPORT = Path(__file__).resolve().parent.parent / "data" / "archive" / "2026-12-13_2026-12-19_cd600abc32e9.pdf"
APPROVED, CLOSURE = "Approved", "Closure Re-Inspection Required"
HEADING = "GENGHIS GRILL - 2100 LOUISIANA BLVD NE, 203 Food Establishment Class C"
INSPECTIONS = 51
GENGHIS_ROWS = 2
Rows = list[list[str]]


def reread(monkeypatch: pytest.MonkeyPatch, find: str, put: str) -> tuple[int, str, tuple[SetAside, ...]]:
    """The December report read with one text changed in its summary table: inspections, problem, set aside."""
    real = InspectionReportParser.summary_rows

    def changed(self: InspectionReportParser, pages: list[int]) -> Rows:
        return [[cell.replace(find, put) for cell in row] for row in real(self, pages)]

    monkeypatch.setattr(InspectionReportParser, "summary_rows", changed)
    reading = read_report(REPORT)
    return len(reading.inspections), reading.problem, reading.set_aside


def test_one_place_set_aside(monkeypatch: pytest.MonkeyPatch) -> None:
    """A place row nothing can split costs that place alone, and its closure is still named."""
    read, problem, (doubt,) = reread(monkeypatch, "GENGHIS GRILL - 2100", "GENGHIS GRILL 2100")
    assert (read, problem) == (INSPECTIONS - GENGHIS_ROWS, "")
    assert (doubt.printed, len(doubt.rows), doubt.closures) == (
        "GENGHIS GRILL 2100 LOUISIANA BLVD NE, 203",
        GENGHIS_ROWS,
        1,
    )


def test_wrong_place_set_aside(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rows under a place their own detail blocks don't name are set aside one by one."""
    read, problem, doubts = reread(monkeypatch, "GENGHIS GRILL - 2100 LOUISIANA", "GENGHIS GRILL - 9 MAIN")
    assert (read, problem, len(doubts)) == (INSPECTIONS - GENGHIS_ROWS, "", GENGHIS_ROWS)
    assert all("its detail block is headed" in doubt.why for doubt in doubts)


def test_new_layout_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    """When most places can't be read it is a new layout: the whole report is refused, not mostly set aside."""
    read, problem, doubts = reread(monkeypatch, " - ", " / ")
    assert (read, doubts) == (0, ())
    assert "inspections can't be read for sure" in problem


@pytest.mark.parametrize(
    ("status", "result", "agrees"),
    [
        pytest.param(CLOSURE, CLOSURE, True, id="both_closed"),
        pytest.param(APPROVED, "Conditional Approved", True, id="milder_difference"),
        pytest.param(APPROVED, CLOSURE, False, id="summary_lost_closure"),
        pytest.param(CLOSURE, APPROVED, False, id="summary_only_closure"),
    ],
)
def test_closure_disagreement(status: str, result: str, *, agrees: bool) -> None:
    """The two pages must agree on whether it was a closure; the city's other differences are left as printed."""
    why = disagreement("GENGHIS GRILL", "2100 LOUISIANA BLVD NE, 203", status, HEADING, result)
    assert (why == "") == agrees


def block(number: str) -> dict[str, str]:
    """A detail block."""
    return {"inspection_id": number, "inspection_date": "12/15/2026", "inspection_result": CLOSURE, "heading": HEADING}


def one_row() -> SummaryReading:
    """A summary table with one inspection, RT-1."""
    titles = ["Inspection Date", "Inspection ID Number", "Inspection Type", "Inspection Status", "Page #"]
    return read_summary([["A - 1 MAIN ST"], titles, ["12/15/2026", "RT-1", "Routine", APPROVED, "4"]])


def test_unlisted_block_named() -> None:
    """A detail block with no summary row is an inspection the table lost."""
    (doubt,) = unlisted(one_row(), {"RT-1": block("RT-1"), "RT-2": block("RT-2")})
    assert (doubt.printed, doubt.closures, doubt.rows) == (HEADING, 1, (f"12/15/2026  RT-2  {CLOSURE}",))


def test_swapped_number_not_lost() -> None:
    """As many blocks as rows: an ID that doesn't match is the city's typo, as on Dec 30, 2025."""
    assert unlisted(one_row(), {"RT-9": block("RT-9")}) == []


@pytest.mark.parametrize(
    ("rows", "refused"), [pytest.param(1, False, id="at_limit"), pytest.param(2, True, id="over_limit")]
)
def test_doubt_share_limit(rows: int, *, refused: bool) -> None:
    """A quarter of the inspections in doubt still stands; more is refused."""
    doubts, read = [SetAside("X", ("row",) * rows, "why")], 3
    if not refused:
        refuse_mostly_doubtful(doubts, read, "week.pdf")
        return
    with pytest.raises(SummaryLayoutError, match="2 of 5 inspections"):
        refuse_mostly_doubtful(doubts, read, "week.pdf")


def test_alert_names_set_aside(tmp_path: Path) -> None:
    """The unreadable list, which fails the site run and opens an issue, names each part and its closures."""
    doubt = SetAside("X CAFE 1 MAIN ST", (f"12/15/2026  RT-1  Routine  {CLOSURE}  4",), "why")
    source = report("2026-12-13", "2026-12-19")
    listing = tmp_path / "unreadable.txt"
    _list_unreadable((replace(source, set_aside=(doubt,)),), listing)
    assert listing.read_text(encoding="utf-8") == (
        f"{source.file}: set aside 'X CAFE 1 MAIN ST', 1 inspection(s), 1 closure(s): why\n"
    )


ROW = f"12/15/2026  RT-1  Routine  {CLOSURE}  <b>4</b>"
NOTICE = "couldn't be read for sure"


def pages_with(tmp_path: Path, printed: str) -> tuple[str, str, str]:
    """The week, month and place pages when an older report, two weeks before the newest, has a part set aside."""
    older = replace(report("2026-10-11", "2026-10-17"), set_aside=(SetAside(printed, (ROW,), "why"),))
    newest = report("2026-10-25", "2026-10-31")
    seen = (replace(visit("2026-10-14", status=CLOSED), report_file=older.file), visit("2026-10-30"))
    data = site_data(Rebuilt(seen, (older, newest)), make_settings(tmp_path), date(2026, 11, 9))
    (place,) = data.places
    return range_page(data, WEEK_RANGE).body, range_page(data, MONTH_RANGE).body, place_page(data, place).body


def test_page_shows_set_aside(tmp_path: Path) -> None:
    """The page whose dates the report touches prints the part, escaped, and counts its closure; other weeks don't."""
    week, month, place = pages_with(tmp_path, "X CAFE 1 MAIN ST")
    assert (NOTICE in week, NOTICE in month, NOTICE in place) == (False, True, False)
    assert "(1 inspection, 1 closure among them)" in month
    assert (
        f"<strong>X CAFE 1 MAIN ST</strong><ul><li>12/15/2026  RT-1  Routine  {CLOSURE}  &lt;b&gt;4&lt;/b&gt;</li>"
        in month
    )


def test_place_page_warned(tmp_path: Path) -> None:
    """A place the set-aside part may be about says so on its own page: its shown status may not be the latest."""
    _week, _month, place = pages_with(tmp_path, "TEST CAFE 100 CENTRAL AVE SW")
    assert "It may be about this place" in place
    assert '<a href="../reports/2026-10-11_2026-10-17_abc.pdf">' in place
