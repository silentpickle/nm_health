# Copyright (c) 2026 nm_health contributors
"""Fresno County: the search, each place's documents, and made-up food inspection reports."""

import gzip
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, fresno_county, fresno_county_form
from nm_health.agencies.collect import Row, SourceError
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.fresno_county_form import UnreadableError, read_report

TODAY = date(2026, 3, 20)
SINCE = date(2026, 3, 1)
DAY = date(2026, 3, 2)
PLACE, DOCUMENT = "FA00000001", "5000001"
FOOD = "FOOD Facility Routine Inspection"
PAGE_HEIGHT = 792
FIRST_LINE, LINE_HIGH, LINES_A_PAGE = 30, 14, 48
MARGIN, LABEL, WORDS = 36, 54, 110
PLAIN, BOLD = "F1", "F2"  # Helvetica and Helvetica-Bold


@dataclass(frozen=True)
class Cited:
    """One violation of a made-up report."""

    code: str = "23"
    title: str = "No rodents or insects observed"
    note: str = "Droppings seen. Call 559-555-0100. Told Pat Example."


def _line(x: int, printed: str, font: str = PLAIN, colour: str = "0 0 0") -> tuple[int, str, str, str]:
    return x, printed, font, colour


def _write_up(item: Cited) -> list[tuple[int, str, str, str]]:
    return [
        _line(MARGIN, f"{item.code}. {item.title}"),
        _line(LABEL, "Violation: Food places shall be kept free of vermin.", BOLD),
        _line(LABEL, "Comments:", BOLD),
        _line(WORDS, "."),
        _line(WORDS, item.note),
        _line(LABEL, "Remedy: Provide pest control.", BOLD),
    ]


def _pdf(pages: Sequence[Sequence[tuple[int, str, str, str]]]) -> bytes:
    kids = " ".join(f"{5 + 2 * n} 0 R" for n in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
    ]
    for number, lines in enumerate(pages):
        stream = "\n".join(
            f"BT /{font} 8 Tf {colour} rg {x} {PAGE_HEIGHT - FIRST_LINE - row * LINE_HIGH} Td ({printed}) Tj ET"
            for row, (x, printed, font, colour) in enumerate(lines)
        )
        media = f"/MediaBox [0 0 612 {PAGE_HEIGHT}] /Resources << /Font << /F1 3 0 R /F2 4 0 R >> >>"
        objects.append(f"<< /Type /Page /Parent 2 0 R {media} /Contents {6 + 2 * number} 0 R >>")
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


def report(
    items: Sequence[Cited] = (),
    *,
    closed: bool = False,
    compliant: Sequence[str] = ("1a",),
    extra: Sequence[tuple[int, str, str, str]] = (),
    title: str = fresno_county_form.FORM_TITLE,
) -> bytes:
    """A made-up report, over as many pages as it takes."""
    lines = [_line(150, title, BOLD)]
    if closed:
        lines.append(_line(480, "FACILITY CLOSED", colour="1 0 0"))
    lines += [
        _line(MARGIN, f"FACILITY ID: {PLACE} RECORD ID: FOOD00000001", BOLD),
        _line(MARGIN, "TEST CAFE"),
        _line(MARGIN, "1 MAIN ST"),
        _line(MARGIN, "TESTVILLE CA 93600"),
        _line(MARGIN, "SAM OWNERSON \\(559\\) 555-0101"),
        _line(MARGIN, "Time In: 03/02/2026 9:00 am"),
        _line(MARGIN, "FSC Name: Lee Certified Exp. Date: 01/01/2030"),
        _line(MARGIN, fresno_county_form.VIOLATIONS_HEADING, BOLD),
        *(line for item in items for line in _write_up(item)),
        *extra,
        _line(MARGIN, "TEMPERATURE CONTROL: none", BOLD),
        _line(MARGIN, fresno_county_form.COMPLIANCE_HEADING, BOLD),
        *(_line(MARGIN, f"{code}. In order") for code in compliant),
        _line(MARGIN, "Received By: Pat Example, Owner Inspected By: Kim Inspector"),
    ]
    pages = [lines[start : start + LINES_A_PAGE] for start in range(0, len(lines), LINES_A_PAGE)]
    numbered = [[*page, _line(480, f"Page {n} of {len(pages)}")] for n, page in enumerate(pages, 1)]
    return _pdf(numbered)


def test_violation_reads_note_without_names() -> None:
    """An item gives its number, title and comments, with phones and the report's names taken out."""
    found = read_report(report([Cited()]), PLACE, DAY)
    (finding,) = found["Findings"]
    assert (finding["Code"], finding["Text"]) == ("23", "No rodents or insects observed")
    assert finding["Note"].startswith("Droppings seen.")
    assert "555-0100" not in finding["Note"]
    assert "Pat Example" not in finding["Note"]
    assert not found["Closed"]
    assert found["Date"] == DAY.isoformat()


def test_clean_report_has_no_violations() -> None:
    """A report with nothing cited reads as none."""
    assert read_report(report(), PLACE, DAY)["Findings"] == []


def test_violations_over_several_pages_read() -> None:
    """Items that run onto later pages are all read."""
    items = [Cited(str(number)) for number in range(10, 30)]
    found = read_report(report(items), PLACE, DAY)
    assert [finding["Code"] for finding in found["Findings"]] == [item.code for item in items]


def test_stamp_reads_as_closed() -> None:
    """The red stamp says the place was closed."""
    assert read_report(report(closed=True), PLACE, DAY)["Closed"]


def test_report_listed_a_day_late_read() -> None:
    """The visit's date is the report's own, when the site lists it a little later."""
    assert read_report(report(), PLACE, date(2026, 3, 3))["Date"] == DAY.isoformat()


@pytest.mark.parametrize(
    ("body", "place", "listed", "why"),
    [
        pytest.param(report(), "FA9", DAY, "facility", id="another_place"),
        pytest.param(report(), PLACE, date(2026, 3, 1), "listed as", id="listed_earlier"),
        pytest.param(report(), PLACE, date(2026, 4, 1), "listed as", id="listed_far_later"),
        pytest.param(report(title="Pool Report"), PLACE, DAY, "don't know", id="other_form"),
        pytest.param(report([Cited("1a")]), PLACE, DAY, "twice", id="also_compliant"),
        pytest.param(report(extra=[_line(MARGIN, "stray words")]), PLACE, DAY, "fits no", id="stray_line"),
        pytest.param(report(extra=[_line(MARGIN, "5. Title only")]), PLACE, DAY, "lacks", id="no_violation_text"),
        pytest.param(b"%PDF-1.4 nothing else", PLACE, DAY, "opens", id="damaged"),
    ],
)
def test_report_not_holding_together_refused(body: bytes, place: str, listed: date, why: str) -> None:
    """A report that fails a check is refused, saying why."""
    with pytest.raises(UnreadableError, match=why):
        read_report(body, place, listed)


# ---------- The site ----------


def _table(rows: Sequence[Row], total: int | None = None) -> str:
    return f'x = {{"data":{{"Data":{json.dumps(list(rows))},"Total":{len(rows) if total is None else total}}}}};'


def _document(number: str = DOCUMENT, title: str = FOOD, day: date = DAY, place: str = PLACE) -> Row:
    return {
        "ID": number,
        "Date": f"{day}T00:00:00",
        "Type": fresno_county.REPORTS_KIND,
        "DocumentTitle": title,
        "FacilityID": place,
        "URL": f"/return-document?id={number}",
    }


class Site:
    """Answers the home page, the search, each place's documents and the reports."""

    def __init__(
        self,
        documents: Sequence[Row],
        reports: dict[str, bytes | int] | None = None,
        count: int | None = None,
        total: int | None = None,
    ) -> None:
        """Hold one place with these documents."""
        self.documents = documents
        self.reports = reports or {}
        self.count = len(documents) if count is None else count
        self.total = total
        self.asked: list[str] = []
        self.forms: list[dict[str, list[str]]] = []

    def send(self, url: str, form: bytes | None) -> forms.Page:
        """The page the address gives, noting that it was asked."""
        self.asked.append(url)
        return forms.Page(url, self._body(url, form))

    def _body(self, url: str, form: bytes | None) -> bytes:
        if url == fresno_county.HOME_URL:
            return b"<form><input name='__RequestVerificationToken' value='tok'></form>"
        if form is not None:
            self.forms.append(parse_qs(form.decode()))
            place = {"ID": PLACE, "Name": "TEST CAFE", "Address": "1 MAIN ST", "City": "TESTVILLE", "ZipCode": "93600"}
            return _table(
                [place | {"PhoneNumber": "559-555-0102", "NumberOfDocuments": self.count}], self.total
            ).encode()
        if url.startswith(fresno_county.PLACE_URL):
            return _table(self.documents).encode()
        body = self.reports[url.rsplit("=", 1)[1]]
        if isinstance(body, int):
            raise HTTPError(url, body, "no", None, None)  # type: ignore[arg-type]
        return body


@pytest.fixture
def quiet(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No waits, on a known day; returns the folder for a fetch."""
    monkeypatch.setattr(fresno_county, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(fresno_county, "today_utc", lambda: datetime(2026, TODAY.month, TODAY.day, tzinfo=UTC))
    return tmp_path / "agency"


def _fetch(monkeypatch: pytest.MonkeyPatch, folder: Path, site: Site) -> collect.Saver:
    monkeypatch.setattr(forms.Session, "_send", lambda _, url, form: site.send(url, form))
    saver = collect.start(folder, "archiver/1", 1, 0)
    fresno_county.fetch(saver, SINCE)
    collect.finish(saver, folder)
    return saver


def _one(body: bytes | int | None = None) -> Site:
    return Site([_document()], {DOCUMENT: report([Cited()], closed=True) if body is None else body})


def test_fetch_saves_rows_not_the_pdf(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A food report becomes a visit; neither the file, a phone nor anyone's name is kept."""
    site = _one()
    _fetch(monkeypatch, quiet, site)
    kept = b"".join(gzip.decompress(path.read_bytes()) for path in quiet.glob("*.gz"))
    for private in (b"%PDF", b"555-010", b"Pat Example", b"OWNERSON", b"Lee Certified", b"Kim Inspector"):
        assert private not in kept
    assert site.forms[0]["searchStartDate"] == ["1/1/2026"]
    (visit,) = fresno_county.read(quiet)
    assert (visit.id, visit.place_id, visit.date) == (DOCUMENT, PLACE, DAY.isoformat())
    assert (visit.name, visit.zip, visit.kind) == ("TEST CAFE", "93600", "Facility Routine Inspection")
    assert (visit.result, visit.order) == (fresno_county.STAMPED, "1")
    assert [finding.code for finding in visit.findings] == ["23"]
    assert visit.link == f"{fresno_county.PLACE_URL}?id={PLACE}"


def test_second_fetch_asks_only_the_search(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Saved document lists and reports aren't asked for again."""
    site = _one()
    _fetch(monkeypatch, quiet, site)
    site.asked.clear()
    _fetch(monkeypatch, quiet, site)
    assert site.asked == [fresno_county.HOME_URL, fresno_county.SEARCH_URL]


def test_unsaved_report_gets_a_fresh_address(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A saved document list has no addresses, so it is shown again before a report is asked for."""
    _fetch(monkeypatch, quiet, _one(500))
    site = _one()
    _fetch(monkeypatch, quiet, site)
    assert f"{fresno_county.PLACE_URL}?id={PLACE}" in site.asked
    (visit,) = fresno_county.read(quiet)
    assert visit.result == fresno_county.STAMPED


def test_other_programs_and_older_reports_left(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Only food businesses' inspections in the window are read; what is left out is counted by reason."""
    titles = ("CUPA Routine Inspection", "Milk General Inspection", "FOOD Cottage Food Routine Inspection", "")
    documents = [_document(str(n), title) for n, title in enumerate(titles, 4)]
    documents.append(_document("3", day=date(2026, 2, 1)))
    site = Site(documents)
    _fetch(monkeypatch, quiet, site)
    assert list(fresno_county.read(quiet)) == []
    said = capsys.readouterr().err
    assert "left out 2 report(s): other programs" in said
    assert "left out 1 report(s): home kitchens" in said
    assert "left out 1 report(s): no standard title, mostly handwritten" in said
    assert not any("return-document" in url for url in site.asked)


def test_report_without_stamp_gives_no_result(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An unstamped report states no result."""
    _fetch(monkeypatch, quiet, _one(report()))
    (visit,) = fresno_county.read(quiet)
    assert (visit.result, visit.findings, visit.order) == (fresno_county.NO_RESULT, (), "0")


def test_unreadable_report_is_set_aside_by_name(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A report that doesn't hold together is named, and its visit says so."""
    _fetch(monkeypatch, quiet, _one(report(title="Pool Report")))
    (visit,) = fresno_county.read(quiet)
    assert [finding.text for finding in visit.findings] == [fresno_county.NOT_READ]
    assert f"set aside {DOCUMENT}" in capsys.readouterr().err


def test_many_unreadable_reports_stop_read(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Too many set aside means the form changed."""
    monkeypatch.setattr(fresno_county, "ENOUGH_TO_JUDGE", 1)
    _fetch(monkeypatch, quiet, _one(report(title="Pool Report")))
    with pytest.raises(SourceError, match="form changed"):
        list(fresno_county.read(quiet))


def test_missing_report_is_reported(quiet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report the site doesn't have is counted as failed."""
    assert len(_fetch(monkeypatch, quiet, _one(404)).failed) == 1


@pytest.mark.parametrize(
    ("site", "error", "why"),
    [
        pytest.param(Site([], total=2), SourceError, "site says", id="rows_missing"),
        pytest.param(Site([_document()], count=2), SourceError, "listed by the search", id="documents_missing"),
        pytest.param(Site([_document(place="FA9")]), WrongPageError, "another place", id="another_place"),
    ],
)
def test_page_not_holding_together_stops_fetch(
    quiet: Path, monkeypatch: pytest.MonkeyPatch, site: Site, error: type[Exception], why: str
) -> None:
    """A page that doesn't hold what was listed stops the fetch."""
    with pytest.raises(error, match=why):
        _fetch(monkeypatch, quiet, site)
