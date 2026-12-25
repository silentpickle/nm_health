# Copyright (c) 2026 nm_health contributors
"""Sonoma County: the document search, and made-up reports laid out as the county's forms."""

import gzip
import json
from collections.abc import Sequence
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError

import pytest

from nm_health.agencies import collect, sonoma_county
from nm_health.agencies.collect import Row
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.sonoma_county_form import (
    GREEN,
    NO_RESULT,
    RED,
    SUSPENSION,
    UnreadableError,
    read_report,
)

PERMIT, OTHER = "PR0000001", "PR0000002"
TODAY, SINCE = date(2026, 3, 20), date(2026, 3, 1)
PAGE_WIDTH, PAGE_HEIGHT, FONT_SIZE, BASELINE = 1275, 1650, 20, 16
LINE_HIGH, PAGE_ONE_TOP, LATER_TOP, SHORT_TOP = 23, 476, 315, 612
GREEN_BOX, RED_BOX = (145, 1390, 15, 15), (714, 1389, 14, 14)
TICK_2_MAJ, TICK_6_MIN = (526, 599, 29, 16), (563, 713, 29, 16)
TICK_34_MIN = (782, 1003, 26, 15)
ONE_PIXEL = (
    "<< /Type /XObject /Subtype /Image /Width 1 /Height 1 /ColorSpace /DeviceGray /BitsPerComponent 8 /Length 1 >>"
    "\nstream\n0\nendstream"
)
Line = tuple[float, float, str]
Picture = tuple[int, int, int, int]
MAJOR = [
    "2. Compliance with communicable disease procedures",
    "Status: MAJ",
    "Type: Corrected On Site.",
    "Inspector Comments: Sick worker sent home. Call 707-555-0100.",
    "Violation Code: The law says so.",
]
MINOR = [
    "34. Warewashing facilities maintained; test strips available",
    "Status: MIN",
    "Type: Repeat.",
    "Inspector Comments: No test strips",
    "at the sink.",
    "Violation Code: More law.",
    "Correct By Date: 03/09/2026",
]


def _pdf(pages: Sequence[tuple[Sequence[Line], Sequence[Picture]]]) -> bytes:
    kids = " ".join(f"{5 + 2 * n} 0 R" for n in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        ONE_PIXEL,
    ]
    for n, (lines, pictures) in enumerate(pages):
        drawn = [
            f"BT /F1 {FONT_SIZE} Tf {x} {PAGE_HEIGHT - top - BASELINE} Td ({said}) Tj ET" for x, top, said in lines
        ]
        drawn += [f"q {w} 0 0 {h} {x} {PAGE_HEIGHT - top - h} cm /Im0 Do Q" for x, top, w, h in pictures]
        stream = "\n".join(drawn)
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] "
            f"/Resources << /Font << /F1 3 0 R >> /XObject << /Im0 4 0 R >> >> /Contents {6 + 2 * n} 0 R >>"
        )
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


def _typed(lines: Sequence[str], top: int) -> list[Line]:
    return [(47, top + n * LINE_HIGH, said) for n, said in enumerate(lines)]


def _report(
    observed: Sequence[str] = (), pictures: Sequence[Picture] = (GREEN_BOX,), *, later: Sequence[str] = ()
) -> bytes:
    """A permanent facility's report: the header, the ticks and the typed observations."""
    header = [
        (35, 218, "Test Cafe"), (577, 218, PERMIT), (962, 218, "03/02/2026"),
        (35, 265, "1 Main St"), (578, 265, "Santa Rosa, CA 95403-1234"), (35, 310, "Holder, Pat"),
    ]  # fmt: skip
    first: list[Line] = [*header, *_typed(["Observations:", *observed], PAGE_ONE_TOP)]
    pages: list[tuple[Sequence[Line], Sequence[Picture]]] = [(first, pictures)]
    if later:
        pages.append((_typed(later, LATER_TOP), ()))
    return _pdf(pages)


def test_normal_report_is_read() -> None:
    """Placard, date, address, and each item with its comments, flags and severity; no law text or phone."""
    found = read_report(_report([*MAJOR, *MINOR], (GREEN_BOX, TICK_2_MAJ, TICK_34_MIN)), PERMIT)
    assert (found["Date"], found["Result"]) == ("2026-03-02", GREEN)
    assert (found["Name"], found["Address"], found["City"], found["Zip"]) == (
        "Test Cafe", "1 Main St", "Santa Rosa", "95403",
    )  # fmt: skip
    major, minor = found["Findings"]
    assert (major["Code"], major["Serious"]) == ("2", True)
    assert major["Note"].startswith("Sick worker sent home.")
    assert major["Note"].endswith("Corrected on site.")
    assert "555-0100" not in major["Note"]
    assert (minor["Code"], minor["Text"], minor["Note"], minor["Serious"]) == (
        "34",
        "Warewashing facilities maintained; test strips available",
        "No test strips at the sink. Repeat violation.",
        False,
    )


def test_clean_report_has_no_findings() -> None:
    """A green placard and nothing typed or ticked."""
    found = read_report(_report(), PERMIT)
    assert (found["Result"], found["Findings"]) == (GREEN, [])


def test_red_placard_is_closed() -> None:
    """The ticked red box, with its notice."""
    observed = [*MAJOR, f"**{SUSPENSION} OF RETAIL FOOD PERMIT**"]
    assert read_report(_report(observed, (RED_BOX, TICK_2_MAJ)), PERMIT)["Result"] == RED


def test_unticked_placard_is_no_result() -> None:
    """No box ticked is no result, not a pass."""
    assert read_report(_report(pictures=()), PERMIT)["Result"] == NO_RESULT


def test_violation_over_page_break() -> None:
    """A title on one page and its status on the next are one item."""
    body = _report(MINOR[:1], (GREEN_BOX, TICK_34_MIN), later=MINOR[1:])
    found = read_report(body, PERMIT)["Findings"]
    assert [(f["Code"], f["Note"]) for f in found] == [("34", "No test strips at the sink. Repeat violation.")]


RUN_ON = [
    "34. Warewashing facilities maintained; test strips available",
    "Status: MIN",
    "Inspector Comments: No test strips at the sink. Violation",
    "Code - More law.",
]


def test_law_text_may_follow_on_the_same_line() -> None:
    """Seen live: 'Violation Code' runs on after the comment, even broken over two lines."""
    [found] = read_report(_report(RUN_ON, (GREEN_BOX, TICK_34_MIN)), PERMIT)["Findings"]
    assert found["Note"] == "No test strips at the sink."


def test_comment_without_an_end_set_aside() -> None:
    """A permanent facility's comment that no law text follows may hold more than the comment."""
    found = read_report(_report([*RUN_ON[:2], "Inspector Comments: No strips."], (GREEN_BOX, TICK_34_MIN)), PERMIT)
    assert "no end" in found["SetAside"]


SIGNED = [(340, 1468, "Pat Inspector"), (340, 1507, "Emailed Sam Operator"), (600, 1558, "2 3")]


def test_short_form_leaves_out_header_and_signatures() -> None:
    """Every page of the short form repeats its header and is signed; neither gets into a comment over pages."""
    header = [(230, 230, "Test Cafe"), (980, 321, "03/02/2026"), (46, 372, PERMIT), (60, 490, "GREENPass")]
    texts = [
        ["Observations:", *RUN_ON[:2]],
        ["Inspector Comments: No test strips", "at the"],
        ["sink. Violation Code - Law."],
    ]
    pages = [([*header, *_typed(lines, SHORT_TOP), *SIGNED], ()) for lines in texts]
    found = read_report(_pdf(pages), PERMIT)
    assert (found["Result"], [f["Note"] for f in found["Findings"]]) == (GREEN, ["No test strips at the sink."])


def test_mobile_comment_may_end_with_its_item() -> None:
    """The mobile form may print no law text after a comment."""
    first = [(35, 212, "Test Cart"), (1050, 212, "03/02/2026"), (597, 258, PERMIT)]
    later = _typed(["Observations:", *RUN_ON[:2], "Inspector Comments: No test strips."], SHORT_TOP)
    body = _pdf([(first, [(600, 700, 29, 16)]), ([*later, (600, 1560, "2 2")], ())])
    [found] = read_report(body, PERMIT)["Findings"]
    assert found["Note"] == "No test strips."


def test_ticks_against_typing_set_aside() -> None:
    """The findings are dropped when the checklist disagrees; the date and placard stay."""
    found = read_report(_report(MINOR, (GREEN_BOX, TICK_6_MIN)), PERMIT)
    assert "Findings" not in found
    assert (found["Result"], "ticked" in found["SetAside"]) == (GREEN, True)


@pytest.mark.parametrize(
    ("body", "permit", "why"),
    [
        (_report([f"**{SUSPENSION}**"]), PERMIT, "notice of suspension"),
        (_report(pictures=(GREEN_BOX, RED_BOX)), PERMIT, "2 placard ticks"),
        (_report(), OTHER, "listed as"),
        (_pdf([([], [])]), PERMIT, "no text layer"),
        (_pdf([([(69, 228, "A laboratory's letter")], [])]), PERMIT, "not one of"),
        (b"%PDF-1.4 nonsense", PERMIT, "not a PDF"),
    ],
)
def test_uncertain_report_is_refused(body: bytes, permit: str, why: str) -> None:
    """A report whose result or identity isn't certain gives nothing."""
    with pytest.raises(UnreadableError, match=why):
        read_report(body, permit)


def _document(
    number: str, name: str = "CAFE", kind: str = sonoma_county.INSPECTION, shown: str = "OleActivePage"
) -> Row:
    values = [name, "1 MAIN ST", kind, "3/2/2026", "3/3/2026"]
    return {
        "ID": f"id/{number}=",
        "Name": f"FA0000001 - {number} - {name}",
        "DisplayType": shown,
        "DisplayColumnValues": [{"Value": value} for value in values],
    }


class Site:
    """The county's answers, remembering what was asked."""

    def __init__(self) -> None:
        """Two places with reports, a scan, a fee and a home kitchen; the search for A is cut short."""
        self.asked: list[str] = []
        self.refused = ""
        self.broken = False
        self.documents = [
            _document(PERMIT),
            _document(OTHER),
            _document("PR0000003", shown="Image"),
            _document("PR0000004", kind="Financial - FOOD"),
            _document("PR0000005", name="ANN'S HOME KITCHEN MEHKO"),
        ]

    def download(self, url: str, *args: object) -> bytes:
        """Answer as the site would."""
        question = args[3] if len(args) > 3 else None
        asked = json.loads(question)["Keywords"][0]["Value"] if isinstance(question, bytes) else url
        if self.refused and self.refused in asked:
            raise HTTPError(url, 403, "refused", None, None)  # type: ignore[arg-type]
        self.asked.append(asked)
        if self.broken:
            return b"<html>Please wait</html>"
        if question is None:
            return _report() if "01" in url else _pdf([([(69, 228, "A letter")], [])])
        found = self.documents if asked in ("B*", "AA*") else []
        return json.dumps({"Truncated": asked == "A*", "Data": found}).encode()


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Site:
    """No waits, few starting letters, on a known day."""
    found = Site()
    monkeypatch.setattr(sonoma_county, "download", found.download)
    monkeypatch.setattr(sonoma_county, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(sonoma_county, "STARTS", "AB")
    monkeypatch.setattr(collect, "RETRY_WAITS", ())
    monkeypatch.setattr(sonoma_county, "today_utc", lambda: datetime(2026, TODAY.month, TODAY.day, tzinfo=UTC))
    return found


def _fetch(folder: Path) -> None:
    saver = collect.start(folder, "archiver/1", 1, 0)
    sonoma_county.fetch(saver, SINCE)
    collect.finish(saver, folder)


def test_fetch_and_read_keep_only_inspections(site: Site, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A cut-short search is split; a scan isn't downloaded; no holder's name or home kitchen is saved."""
    _fetch(tmp_path / "raw")
    visits = list(sonoma_county.read(tmp_path / "raw"))
    assert [(v.place_id, v.date, v.result) for v in visits] == [(PERMIT, "2026-03-02", GREEN)]
    assert {"A*", "AA*", "AB*", "A *", "B*"} <= set(site.asked)
    assert sum("Document" in asked for asked in site.asked) == len((PERMIT, OTHER))
    assert "a scanned image" in capsys.readouterr().err
    saved = b"".join(gzip.decompress(f.read_bytes()) for f in (tmp_path / "raw").glob("*.gz"))
    assert b"Holder" not in saved
    assert b"MEHKO" not in saved


def test_wrong_answer_stops_fetch(site: Site, tmp_path: Path) -> None:
    """A page that isn't the list is never read as an empty list."""
    site.broken = True
    with pytest.raises(WrongPageError):
        _fetch(tmp_path / "raw")


def test_resumed_fetch_asks_nothing_twice(site: Site, tmp_path: Path) -> None:
    """A fetch stopped by a refusal goes on from where it was."""
    site.refused = OTHER[-2:] + "%3D"
    with pytest.raises(HTTPError):
        _fetch(tmp_path / "raw")
    site.refused = ""
    _fetch(tmp_path / "raw")
    assert len(site.asked) == len(set(site.asked))
