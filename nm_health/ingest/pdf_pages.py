# Copyright (c) 2026 nm_health contributors
"""Every read of the city's PDFs goes through here, with pdfplumber.

Two readings. Page text, in position order, for markers and the detail pages. And the summary table's rows and cells,
taken from the PDF's own tags. Both leave out what the PDF marks as page decoration ("Artifact"), such as the
"Page 3 of 22" footer.

pdfplumber is pure Python and several times slower than poppler, and one run reads each archived PDF several times
(rebuild, audit, site), so each reading is cached for the life of the process, keyed by the file's path, size and
modification time.
Why: docs/DESIGN.md#reading-the-pdfs
"""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from functools import cache
from pathlib import Path
from typing import Any

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.pdf import PDF
from pdfplumber.utils.exceptions import PdfminerException

ARTIFACT = "Artifact"  # the marked-content tag a PDF gives page decoration: running headers, footers, page numbers
PARAGRAPH_GAP = 0.5  # a gap between two lines wider than this share of a line's height starts a new paragraph
TABLE_ROW = "TR"

Element = dict[str, Any]  # a node of pdfplumber's structure tree


class UnreadablePdfError(RuntimeError):
    """The file is not a PDF pdfplumber can open; the message names it."""


def _is_content(obj: dict[str, Any]) -> bool:
    return obj.get("tag") != ARTIFACT


def _starts_paragraph(previous: dict[str, Any], line: dict[str, Any]) -> bool:
    height = float(previous["bottom"]) - float(previous["top"])
    return float(line["top"]) - float(previous["bottom"]) > PARAGRAPH_GAP * height


def page_text(page: Page) -> str:
    """A page's text line by line, top to bottom, with a blank line between paragraphs and no page decoration."""
    out: list[str] = []
    previous: dict[str, Any] | None = None
    for line in page.filter(_is_content).extract_text_lines(layout=False, strip=True):
        if previous is not None and _starts_paragraph(previous, line):
            out.append("")
        out.append(str(line["text"]))
        previous = line
    return "\n".join(out)


def _open(pdf_path: Path, pages: Sequence[int] | None) -> PDF:
    try:
        return pdfplumber.open(pdf_path, pages=None if pages is None else list(pages))
    except PdfminerException as error:
        msg = f"{pdf_path.name}: not a readable PDF ({error})"
        raise UnreadablePdfError(msg) from error


def _version(pdf_path: Path) -> tuple[int, int]:
    """What a cached reading is keyed by besides the path: a rewritten file reads afresh."""
    stat = pdf_path.stat()
    return stat.st_size, stat.st_mtime_ns


def _pages_key(pages: Sequence[int] | None) -> tuple[int, ...] | None:
    return None if pages is None else tuple(pages)


def page_texts(pdf_path: Path, pages: Sequence[int] | None = None) -> list[str]:
    """The text of each page (or of the 1-based `pages` given), in order."""
    return list(_page_texts(pdf_path, _version(pdf_path), _pages_key(pages)))


@cache
def _page_texts(pdf_path: Path, _version: tuple[int, int], pages: tuple[int, ...] | None) -> tuple[str, ...]:
    with _open(pdf_path, pages) as pdf:
        return tuple(page_text(page) for page in pdf.pages)


def _marked_text(page: Page) -> dict[int, str]:
    """Text by marked-content id: the link from the structure tree's elements to the characters they hold."""
    text: dict[int, str] = defaultdict(str)
    for char in page.chars:
        mcid = char.get("mcid")
        if mcid is not None:
            text[int(mcid)] += str(char["text"])
    return text


def _element_text(element: Element, text: dict[int, str]) -> str:
    own = " ".join(text[mcid] for mcid in element.get("mcids", []))
    parts = [own, *(_element_text(child, text) for child in element.get("children", []))]
    return " ".join(" ".join(parts).split())


def _rows(element: Element, text: dict[int, str]) -> Iterator[list[str]]:
    if element["type"] == TABLE_ROW:
        yield [_element_text(cell, text) for cell in element.get("children", [])]
        return
    for child in element.get("children", []):
        yield from _rows(child, text)


def table_rows(pdf_path: Path, pages: Sequence[int]) -> list[list[str]]:
    """Every tagged table row on the 1-based `pages`, in order, as its cells' text (an empty cell is "")."""
    return [list(row) for row in _table_rows(pdf_path, _version(pdf_path), tuple(pages))]


def _page_rows(page: Page) -> Iterator[tuple[str, ...]]:
    text = _marked_text(page)
    for element in page.structure_tree:
        yield from (tuple(row) for row in _rows(element, text))


@cache
def _table_rows(pdf_path: Path, _version: tuple[int, int], pages: tuple[int, ...]) -> tuple[tuple[str, ...], ...]:
    with _open(pdf_path, pages) as pdf:
        return tuple(row for page in pdf.pages for row in _page_rows(page))
