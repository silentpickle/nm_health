# Copyright (c) 2026 nm_health contributors
"""Brazos County: the lists, the histories, and made-up reports on the county's form."""

import gzip
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest

from nm_health.agencies import brazos_county, collect, forms
from nm_health.agencies.brazos_county_form import TITLES, Expected, UnreadableError, read_report
from nm_health.agencies.collect import Row

TODAY, DAY, SINCE = date(2026, 3, 20), date(2026, 3, 2), date(2026, 3, 1)
PERMIT = "RF-000001"
PAGE_WIDTH, PAGE_HEIGHT = 595, 842
ROW_HIGH, FONT_SIZE, TEXT_INSET = 14, 7, 3
TOP = 40
ITEM_CELLS = (30, 45, 60, 75, 90, 105, 500, 520)  # five marks, the text, the repeat column
OUT, IN, CORRECTED = 0, 1, 4  # which mark cell
ITEM_COUNT = 47
TWO_ITEMS = {2: "3", 34: "1"}  # item: the points written in its OUT box
TWO_ITEMS_SCORE = 96
BLANK = "blank"  # in place of points: the item is not marked at all
TICK_CODE = "!"  # the second font prints this as a check mark
FONTS = "<< /Font << /F1 3 0 R /F2 4 0 R >> >>"
CMAP = (
    "/CIDInit /ProcSet findresource begin 12 dict begin begincmap "
    "1 begincodespacerange <00> <FF> endcodespacerange "
    "1 beginbfchar <21> <2713> endbfchar endcmap end end"
)
FIRST, SECOND = "1001", "1002"


class Sheet:
    """A page's drawing commands, measured from the top."""

    def __init__(self) -> None:
        """Start blank."""
        self.drawn: list[str] = []

    def write(self, x: float, top: float, printed: str) -> None:
        """A line of text in a cell whose top edge is at top; check marks come out of the second font."""
        parts = printed.split("✓")
        for number, part in enumerate(parts):
            self._show(x, top, "F1", part)
            x += len(part) * FONT_SIZE / 2
            if number + 1 < len(parts):
                self._show(x, top, "F2", TICK_CODE)
                x += FONT_SIZE

    def _show(self, x: float, top: float, font: str, printed: str) -> None:
        escaped = printed.replace("(", "\\(").replace(")", "\\)")
        base = PAGE_HEIGHT - top - ROW_HIGH + TEXT_INSET
        self.drawn.append(f"BT /{font} {FONT_SIZE} Tf {x} {base} Td ({escaped}) Tj ET")

    def row(self, top: float, edges: Sequence[float], cells: Sequence[str]) -> None:
        """A row of ruled cells."""
        for left, right, printed in zip(edges, edges[1:], cells, strict=False):
            self.drawn.append(f"0.5 w {left} {PAGE_HEIGHT - top - ROW_HIGH} {right - left} {ROW_HIGH} re S")
            self.write(left + TEXT_INSET, top, printed)


def _pdf(sheet: Sheet) -> bytes:
    stream = "\n".join(sheet.drawn)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [6 0 R] /Count 1 >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 5 0 R >>",
        f"<< /Length {len(CMAP)} >>\nstream\n{CMAP}\nendstream",
        f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] /Resources {FONTS} /Contents 7 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
    ]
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


def _marks(points: str) -> list[str]:
    marks = [""] * 5
    if points == BLANK:
        return marks
    if points:
        marks[OUT], marks[CORRECTED] = points, "✓"
    else:
        marks[IN] = "✓"
    return marks


def _report(
    score: str,
    out: dict[int, str],
    *,
    follow_up: bool = False,
    title: str = TITLES[0],
    items: int = ITEM_COUNT,
) -> bytes:
    sheet = Sheet()
    sheet.write(30, TOP - ROW_HIGH * 2, title)
    sheet.row(TOP, (105, 300, 520), (f"Date: {DAY:%m/%d/%Y}", f"License/Permit#: {PERMIT}"))
    boxes = "✓Yes No" if follow_up else "Yes ✓ No"
    where = "Physical Address: 1 MAIN ST, TX, BRYAN, 77803"
    sheet.row(TOP + ROW_HIGH, (105, 360, 450, 520), (where, f"Follow-Up: {boxes}", score))
    for number in range(1, items + 1):
        cells = [*_marks(out.get(number, "")), f"{number}. Rule number {number}", ""]
        sheet.row(TOP + ROW_HIGH * (number + 1), ITEM_CELLS, cells)
    return _pdf(sheet)


def _read(body: bytes) -> Row:
    return read_report(body, Expected(PERMIT, DAY))


def test_marked_items_are_read() -> None:
    """The items with points are the violations, and the score agrees with them."""
    found = _read(_report(str(TWO_ITEMS_SCORE), TWO_ITEMS, follow_up=True))
    assert [(f["Code"], f["Text"], f["Note"]) for f in found["Findings"]] == [
        ("2", "Rule number 2", "Corrected on site."),
        ("34", "Rule number 34", "Corrected on site."),
    ]
    assert (found["Score"], found["FollowUp"]) == (str(TWO_ITEMS_SCORE), True)
    assert (found["Address"], found["City"], found["Zip"]) == ("1 MAIN ST", "Bryan", "77803")


def test_clean_report_is_read() -> None:
    """Nothing marked and full marks."""
    found = _read(_report("100", {}, title=TITLES[1]))
    assert (found["Score"], found["FollowUp"], found["Findings"]) == ("100", False, [])


@pytest.mark.parametrize(
    ("score", "out", "why"),
    [("100", TWO_ITEMS, "points are marked"), ("98", {2: "2"}, "not 3 points")],
)
def test_contradicting_report_is_refused(score: str, out: dict[int, str], why: str) -> None:
    """A score or a number of points that disagrees with the form."""
    with pytest.raises(UnreadableError, match=why):
        _read(_report(score, out))


def test_blank_item_needs_a_score_that_agrees() -> None:
    """Seen live: items left blank or missing. The score shows nothing is hidden; without one it can't."""
    for out, items in ((TWO_ITEMS | {25: BLANK}, ITEM_COUNT), (TWO_ITEMS, 43)):
        found = _read(_report(str(TWO_ITEMS_SCORE), out, items=items))
        assert [f["Code"] for f in found["Findings"]] == ["2", "34"]
        with pytest.raises(UnreadableError, match="points are marked"):
            _read(_report("93", out, items=items))
        with pytest.raises(UnreadableError, match="no score to check"):
            _read(_report("PS", out, items=items))


def test_wrong_page_is_refused() -> None:
    """Another form, another place's report, and a page that is no PDF."""
    with pytest.raises(UnreadableError, match="not the county's"):
        _read(_report("100", {}, title="Opening Inspection for Establishment"))
    with pytest.raises(UnreadableError, match="listed as"):
        read_report(_report("100", {}), Expected("RF-000002", DAY))
    with pytest.raises(UnreadableError, match="not a PDF"):
        _read(b"%PDF-1.4 nonsense")


class Site:
    """The county's answers, remembering what was asked."""

    def __init__(self, reports: dict[str, bytes]) -> None:
        """One place with an inspection for each report, and a permit check."""
        self.reports = reports
        self.asked: list[str] = []
        self.refused = ""

    def send(self, session: forms.Session[forms.Page], url: str, form: bytes | None) -> forms.Page:
        """Answer as the site would."""
        asked = url.removeprefix(brazos_county.SITE) + (form or b"").decode()
        if self.refused and asked.endswith(self.refused):
            raise HTTPError(url, 403, "refused", None, None)  # type: ignore[arg-type]
        self.asked.append(asked)
        return session.shown(url, self._body(asked))

    def _body(self, asked: str) -> bytes:
        if "DownloadInspection" in asked:
            return self.reports[asked.rpartition("key")[2]]
        if "GetAllInspections" in asked:
            purposes = [*((number, "Routine") for number in self.reports), ("9", "Opening Inspection")]
            rows = [
                {"id": int(number), "inspectionDate": f"{DAY}T00:00:00", "purpose": purpose,
                 "encryptedId": f"key{number}", "inspectedBy": "Jane Roe"}
                for number, purpose in purposes
            ]  # fmt: skip
            return json.dumps({"data": rows}).encode()
        kind = asked[-2:]
        place: dict[str, str] = {"permitNumber": PERMIT, "name": "CAFE", "address": "1 MAIN ST", "encryptedId": "place"}
        place["applicationCode"] = kind
        listed: list[Row] = [place] if kind == "RF" else [{**place, "permitNumber": None}]
        return json.dumps({"data": listed}).encode()


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    """No waits, on a known day."""
    found = Site({FIRST: _report(str(TWO_ITEMS_SCORE), TWO_ITEMS), SECOND: _report("50", {})})

    def send(session: forms.Session[forms.Page], url: str, form: bytes | None) -> forms.Page:
        return found.send(session, url, form)

    monkeypatch.setattr(forms.Session, "_send", send)
    monkeypatch.setattr(brazos_county, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(brazos_county, "today_utc", lambda: datetime(2026, TODAY.month, TODAY.day, tzinfo=UTC))
    return found


def _fetch(folder: Path) -> None:
    saver = collect.start(folder, "archiver/1", 1, 0)
    brazos_county.fetch(saver, SINCE)
    collect.finish(saver, folder)


def test_resumed_fetch_asks_nothing_twice(site: Site, tmp_path: Path) -> None:
    """A fetch stopped by a refusal goes on from where it was."""
    site.refused = f"key{SECOND}"
    with pytest.raises(HTTPError):
        _fetch(tmp_path / "raw")
    site.refused = ""
    _fetch(tmp_path / "raw")
    assert len(site.asked) == len(set(site.asked))
    assert sum(asked.endswith(f"key{SECOND}") for asked in site.asked) == 1


def test_unread_report_still_shows_its_visit(site: Site, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A report set aside is named; no inspector's name is saved, and the permit check is no visit."""
    _fetch(tmp_path / "raw")
    visits = {visit.id: visit for visit in brazos_county.read(tmp_path / "raw")}
    assert list(visits) == [FIRST, SECOND]
    assert visits[FIRST].score == str(TWO_ITEMS_SCORE)
    assert [f.serious for f in visits[FIRST].findings] == [True, False]
    assert [f.text for f in visits[SECOND].findings] == [brazos_county.NOT_READ]
    assert f"set aside {SECOND}" in capsys.readouterr().err
    assert all(b"Jane Roe" not in gzip.decompress(f.read_bytes()) for f in (tmp_path / "raw").glob("*.gz"))
    assert not any("key9" in asked for asked in site.asked)
