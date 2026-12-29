# Copyright (c) 2026 nm_health contributors
"""Damage a real weekly report many ways; each must read exactly as the original or be skipped and named.

Never a crash (one bad report used to stop the whole site build) and never a silent misreading: rows under the wrong
place, rows lost, page decoration in the text. Every case runs the real rebuild on a scratch archive holding only the
damaged copy, recorded in the manifest as the archive would record it.
"""

import hashlib
import io
import json
import secrets
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pypdf
import pypdfium2
import pytest
from pypdf.generic import ArrayObject, DictionaryObject, NameObject

from nm_health.model import Inspection
from nm_health.rebuild import EMPTY_SUMMARY, FILE_MISSING, LAYOUT_UNREADABLE, NO_KNOWN_LAYOUT, Report, rebuild
from tests.test_archive import make_settings

SOURCE = Path(__file__).resolve().parent.parent / "data" / "archive" / "2026-11-22_2026-11-28_1e6428afa08a.pdf"
WEEK = {"week_start": "2026-11-22", "week_end": "2026-11-28", "seen_at": "2026-12-03"}
PAGES = 22  # the source report's page count, as its footers print it
HALF = 2
ZEROED_BYTES = 20_000  # enough to wipe the page tree in the middle of the file
QUARTER_TURN = 90
PAGE_WIDTH = b"/MediaBox[0.0 0.0 612.0"
BROKEN_WIDTH = b"/MediaBox[0.0 0.0 /none"
RENDER_SCALE = 1
CLOUDFLARE_PAGE = b"<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>Checking</body></html>"
UNREADABLE_PDF = "not a readable PDF"
OUT_OF_ORDER = "pages out of order or missing"

Damage = Callable[[], bytes | None]  # the damaged file's bytes; None leaves the file out of the archive


def _saved(writer: pypdf.PdfWriter) -> bytes:
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def _rewritten(edit: Callable[[pypdf.PdfWriter], None]) -> bytes:
    writer = pypdf.PdfWriter(clone_from=pypdf.PdfReader(SOURCE))
    edit(writer)
    return _saved(writer)


def _kept_pages(order: list[int]) -> bytes:
    writer = pypdf.PdfWriter(clone_from=pypdf.PdfReader(SOURCE))
    kept = [writer.pages[index] for index in order]
    for _ in range(len(writer.pages)):
        writer.remove_page(0)
    for page in kept:
        writer.add_page(page)
    return _saved(writer)


def _pdfium_saved(document: pypdfium2.PdfDocument) -> bytes:
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _strip_tags(writer: pypdf.PdfWriter) -> None:
    root = writer.root_object
    for key in ("/StructTreeRoot", "/MarkInfo"):
        root.pop(NameObject(key), None)


def _empty_tag_tree(writer: pypdf.PdfWriter) -> None:
    tree = writer.root_object["/StructTreeRoot"].get_object()
    assert isinstance(tree, DictionaryObject)
    tree[NameObject("/K")] = ArrayObject()


def _footer_as_content(writer: pypdf.PdfWriter) -> None:
    for page in writer.pages:
        contents = page.get_contents()
        assert contents is not None
        contents.set_data(contents.get_data().replace(b"/Artifact", b"/Span"))
        page.replace_contents(contents)


def _rotate(writer: pypdf.PdfWriter) -> None:
    for page in writer.pages:
        page.rotate(QUARTER_TURN)


def _encrypt(writer: pypdf.PdfWriter) -> None:
    lock = secrets.token_urlsafe()  # a throwaway password nobody knows: the reader must refuse the file
    writer.encrypt(user_password=lock, owner_password=lock, algorithm="RC4-128")


def _scanned() -> bytes:
    images = [page.render(scale=RENDER_SCALE).to_pil().convert("RGB") for page in pypdfium2.PdfDocument(SOURCE)]
    out = io.BytesIO()
    images[0].save(out, format="PDF", save_all=True, append_images=images[1:])
    return out.getvalue()


def _zeroed_middle() -> bytes:
    data = bytearray(SOURCE.read_bytes())
    middle = len(data) // HALF
    data[middle : middle + ZEROED_BYTES] = bytes(ZEROED_BYTES)
    return bytes(data)


def _page_size_broken() -> bytes:
    """Opens, then fails when a page is read: each page's width is a name, not a number."""
    return SOURCE.read_bytes().replace(PAGE_WIDTH, BROKEN_WIDTH)


def _first_page_twice() -> bytes:
    document = pypdfium2.PdfDocument(SOURCE)
    document.import_pages(pypdfium2.PdfDocument(SOURCE), [0], index=1)
    return _pdfium_saved(document)


def _resaved_by_pdfium() -> bytes:
    return _pdfium_saved(pypdfium2.PdfDocument(SOURCE))


def _no_edit(_writer: pypdf.PdfWriter) -> None:
    """A plain re-save: a valid PDF that pdfplumber's per-page tag reader used to crash on."""


SAME = ""  # expected outcome: reads exactly as the undamaged report
FAULTS: list[tuple[str, Damage, str]] = [
    ("F1_truncated_file", lambda: SOURCE.read_bytes()[: SOURCE.stat().st_size // HALF], UNREADABLE_PDF),
    ("F2_empty_file", lambda: b"", UNREADABLE_PDF),
    ("F3_html_page", lambda: CLOUDFLARE_PAGE, UNREADABLE_PDF),
    ("F4_encrypted_file", lambda: _rewritten(_encrypt), UNREADABLE_PDF),
    ("F5_tags_stripped", lambda: _rewritten(_strip_tags), EMPTY_SUMMARY),
    ("F6_tags_emptied", lambda: _rewritten(_empty_tag_tree), EMPTY_SUMMARY),
    ("F7_footer_untagged", lambda: _rewritten(_footer_as_content), "not marked as page decoration"),
    ("F8_summary_dropped", lambda: _kept_pages(list(range(1, PAGES))), "printed 'Page 2 of 22'"),
    ("F9_details_dropped", lambda: _kept_pages([0, 1]), NO_KNOWN_LAYOUT),
    ("F10_pages_reversed", lambda: _kept_pages(list(range(PAGES - 1, -1, -1))), "printed 'Page 22 of 22'"),
    ("F11_page_duplicated", _first_page_twice, "printed 'Page 1 of 22'"),
    ("F12_pages_rotated", lambda: _rewritten(_rotate), EMPTY_SUMMARY),
    ("F13_scanned_images", _scanned, NO_KNOWN_LAYOUT),
    ("F14_zeroed_middle", _zeroed_middle, OUT_OF_ORDER),
    ("F15_last_dropped", lambda: _kept_pages(list(range(PAGES - 1))), "count 22 pages, the file has 21"),
    ("F16_file_missing", lambda: None, FILE_MISSING),
    ("F17_resaved_pypdf", lambda: _rewritten(_no_edit), SAME),
    ("F18_resaved_pdfium", _resaved_by_pdfium, SAME),
    ("F19_page_broken", _page_size_broken, UNREADABLE_PDF),
]


def run(tmp_path: Path, data: bytes | None) -> tuple[Report, tuple[Inspection, ...]]:
    """Rebuild a scratch archive holding only this file, its sha256 in the manifest as the archive records it."""
    settings = make_settings(tmp_path)
    settings.archive_dir.mkdir(parents=True)
    if data is not None:
        (settings.archive_dir / SOURCE.name).write_bytes(data)
    sha256 = hashlib.sha256(data or b"").hexdigest()
    entry = {"file": SOURCE.name, "sha256": sha256, **WEEK}
    settings.manifest.write_text(json.dumps(entry) + "\n", encoding="utf-8")
    rebuilt = rebuild(settings)
    (report,) = rebuilt.reports
    return report, rebuilt.inspections


def comparable(inspections: tuple[Inspection, ...]) -> list[Inspection]:
    """Every field of every inspection but the file it came from, in a fixed order."""
    return sorted((replace(i, report_file="") for i in inspections), key=lambda i: (i.inspection_id, i.date))


@pytest.fixture(scope="module")
def original(tmp_path_factory: pytest.TempPathFactory) -> list[Inspection]:
    """What the undamaged report reads as."""
    report, inspections = run(tmp_path_factory.mktemp("original"), SOURCE.read_bytes())
    assert not report.problem
    return comparable(inspections)


@pytest.mark.parametrize(
    ("damage", "expected"), [(make, want) for _name, make, want in FAULTS], ids=[n for n, *_ in FAULTS]
)
def test_damaged_report_read_or_named(
    damage: Damage, expected: str, original: list[Inspection], tmp_path: Path
) -> None:
    """The run finishes; the report reads exactly as the original, or is skipped with the expected reason."""
    report, inspections = run(tmp_path, damage())
    if expected == SAME:
        assert (report.problem, comparable(inspections)) == ("", original)
        return
    assert (report.layout, inspections) == (LAYOUT_UNREADABLE, ())
    assert expected in report.problem
