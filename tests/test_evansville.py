# Copyright (c) 2026 nm_health contributors
"""Evansville's two weekly PDFs: joined by week and place, checked against themselves, never dated by guesswork."""

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import pytest

from nm_health.agencies import collect, evansville
from nm_health.agencies.forms import Page, Session
from nm_health.agencies.record import Visit

SINCE = date(2026, 1, 1)
UPLOADS = "vanderburghhealth.org/wp-content/uploads/2026/12"
ALL_URL, VIOLATIONS_URL = f"https://{UPLOADS}/week-all.pdf", f"https://{UPLOADS}/week-vio.pdf"
WEEK = "[ (Inspection) Inspection Date between '11/29/2026 and 12/05/2026' ]"
ALL_TITLES = ("(Facility) Facility Name", "(Facility) Address", "Inspection Date", "Number of Violations", "Comments")
VIOLATION_TITLES = ("(Facility) Facility Name", "(Facility) Address", "Violation Type", "Observation", "Comments")
CLEAN = ("TEST CAFE", "1 MAIN ST", "December 4, 2026", "0", "Fine.")
CITED = ("TEST DINER", "2 MAIN ST", "December 3, 2026", "1", "")
FOUND = ("TEST DINER", "2 MAIN ST", "Pf", "No soap.", "")
LEFT, COLUMN, TOP, HEIGHT, PAGE_HEIGHT, SIZE = 28, 111, 40, 20, 792, 6
Line = Sequence[str]


def _escaped(words: str) -> str:
    return words.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _cell(words: str, column: int, line: int, width: int = COLUMN) -> str:
    x, y = LEFT + column * COLUMN, PAGE_HEIGHT - TOP - (line + 1) * HEIGHT
    return f"{x} {y} {width} {HEIGHT} re S BT /F1 {SIZE} Tf {x + 2} {y + SIZE} Td ({_escaped(words)}) Tj ET\n"


def _page(title: str, lines: Sequence[Line]) -> str:
    """One page's drawing: the title across the top, then a ruled table."""
    drawn = _cell(title, 0, 0, COLUMN * len(ALL_TITLES))
    return drawn + "".join(
        _cell(words, c, n, COLUMN) for n, line in enumerate(lines, 1) for c, words in enumerate(line)
    )


def pdf(*pages: str) -> bytes:
    """A PDF of the drawings."""
    kids = " ".join(f"{4 + 2 * n} 0 R" for n in range(len(pages)))
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for n, drawn in enumerate(pages):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 {PAGE_HEIGHT}] /Contents {5 + 2 * n} 0 R "
            "/Resources << /Font << /F1 3 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(drawn)} >>\nstream\n{drawn}endstream")
    body = "%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{content}\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    trailer = f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF"
    return f"{body}xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}{trailer}".encode("latin-1")


def inspections(*lines: Line) -> bytes:
    """The week's list of inspections."""
    return pdf(_page(WEEK, [ALL_TITLES, *lines]))


def violations(*lines: Line) -> bytes:
    """The week's list of violations."""
    return pdf(_page(WEEK, [VIOLATION_TITLES, *lines]))


def listed(*urls: tuple[str, str]) -> bytes:
    """The county's list with these links."""
    links = "".join(f'<a href="{url}">December Week 1<br>{label}</a>' for url, label in urls)
    return f"<html><body>{links}</body></html>".encode()


BOTH = listed(
    (ALL_URL.replace("https", "http"), "No Violations"), (VIOLATIONS_URL.replace("https", "http"), "Violations")
)


def fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, every: bytes, cited: bytes, page: bytes = BOTH
) -> collect.Saver:
    """Fetch a list of one week and its two PDFs."""
    answers = {evansville.LIST_URL: page, ALL_URL: every, VIOLATIONS_URL: cited}

    def send(_session: object, url: str, _form: object) -> Page:
        return Page(url, answers[url])

    monkeypatch.setattr(Session, "_send", send)
    monkeypatch.setattr(evansville, "PAUSE_SECONDS", 0)
    saver = collect.start(tmp_path / "agency", "test", 1, 0)
    evansville.fetch(saver, SINCE)
    return saver


def read(saver: collect.Saver) -> list[Visit]:
    """The fetched visits."""
    return list(evansville.read(saver.folder))


def test_violations_joined_to_their_date(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A clean inspection, and one whose violation comes from the other PDF."""
    clean, cited = read(fetched(tmp_path, monkeypatch, inspections(CLEAN, CITED), violations(FOUND)))
    assert (clean.name, clean.date, clean.findings) == ("TEST CAFE", "2026-12-04", ())
    assert (cited.date, cited.link) == ("2026-12-03", ALL_URL)
    [finding] = cited.findings
    assert (finding.code, finding.text, finding.note, finding.serious) == (
        "Pf",
        "Priority foundation item",
        "No soap.",
        False,
    )


def test_undated_violations_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Violations whose inspection has no date are not given one."""
    undated = ("ODD PLACE", *FOUND[1:])
    saver = fetched(tmp_path, monkeypatch, inspections(CLEAN, CITED), violations(FOUND, undated))
    assert [visit.name for visit in read(saver)] == ["TEST CAFE", "TEST DINER"]
    assert "1 other inspection(s) with violations and no date" in capsys.readouterr().err


@pytest.mark.parametrize("cited", [violations(FOUND), b"not a PDF"], ids=["violations_undated", "report_unreadable"])
def test_week_of_only_clean_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], cited: bytes
) -> None:
    """A week that dates only its clean inspections, or lacks its violations, isn't shown as a spotless week."""
    assert not read(fetched(tmp_path, monkeypatch, inspections(CLEAN), cited))
    assert "left out 1 week(s)" in capsys.readouterr().err


def test_count_that_differs_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An inspection whose violations aren't all there is not shown as if they were."""
    two = (*CITED[:3], "2", "")
    assert not read(fetched(tmp_path, monkeypatch, inspections(two), violations(FOUND)))
    assert "1 dated one(s)" in capsys.readouterr().err


def test_bad_row_left_out_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """One row with an unreadable count is named; the rest are kept."""
    odd = ("ODD PLACE", "3 MAIN ST", "December 2, 2026", "N 0", "")
    others = [(f"TEST CAFE {n}", *CLEAN[1:]) for n in "ABC"]
    saver = fetched(tmp_path, monkeypatch, inspections(odd, *others, CITED), violations(FOUND))
    assert len(read(saver)) == len([*others, CITED])
    assert "ODD PLACE's row can't be read" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("broken", "why"),
    [
        (b"not a PDF", "not a readable PDF"),
        (pdf(_page("Media Report", [ALL_TITLES, CLEAN])), "which week"),
        (inspections(), "no rows"),
        (inspections(("", "1 MAIN ST", *CLEAN[2:])), "no place"),
        (inspections((*CLEAN[:2], "December 24, 2026", "0", "")), "can't be read"),
        (pdf(_page(WEEK, [ALL_TITLES, CLEAN]), _page("", [CITED])), "no place to belong to"),
        (pdf(_page(WEEK, [("Name", "Street"), ("TEST CAFE", "1 MAIN ST")])), "expected columns"),
    ],
    ids=["not-pdf", "no-week", "no-rows", "no-name", "outside-week", "page-without-titles", "other-columns"],
)
def test_untrusted_report_set_aside(
    broken: bytes, why: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A PDF that doesn't check out is named and counted, and the other is still read."""
    saver = fetched(tmp_path, monkeypatch, broken, violations(FOUND))
    said = capsys.readouterr().err
    assert why in said
    assert "1 of 2 report(s) set aside" in said
    assert [row["url"] for row in saver.files] == [VIOLATIONS_URL]


def test_closing_page_without_rows_allowed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The disclaimer's page holds no table of places."""
    every = pdf(_page(WEEK, [ALL_TITLES, CLEAN, CITED]), _page("Disclaimer", []))
    assert len(read(fetched(tmp_path, monkeypatch, every, violations(FOUND)))) == len([CLEAN, CITED])


def test_missing_list_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page without both kinds of report is not the county's list."""
    with pytest.raises(collect.SourceError):
        fetched(tmp_path, monkeypatch, b"", b"", listed((ALL_URL, "No Violations")))
