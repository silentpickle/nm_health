# Copyright (c) 2026 nm_health contributors
"""Read PDF text, table tags and page decoration; cache readings per process.

Why: docs/DESIGN.md#reading-the-pdfs
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import pdfplumber
from pdfplumber.page import Page
from pdfplumber.pdf import PDF
from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException

ARTIFACT = "Artifact"  # the marked-content tag a PDF gives page decoration: running headers, footers, page numbers
PARAGRAPH_GAP = 0.5  # a gap between two lines wider than this share of a line's height starts a new paragraph
TABLE_ROW = "TR"
HYPHEN = "-"
STRUCTURE_ROOT = "StructTreeRoot"  # the catalog entry a tagged PDF has
PAGE_FOOTER_RE = re.compile(r"Page\s*(\d+)\s*of\s*(\d+)")  # "Page 3 of 22": the page's position, the total
# A damaged file can fail when it is opened or only once a page is read.
DAMAGED = (PdfminerException, MalformedPDFException)
# pdfplumber's tag reader fails on some spec-valid trees with these (a TypeError on a null entry, its own asserts).
TAG_READER_ERRORS = (TypeError, KeyError, AssertionError)

Element = dict[str, Any]  # a node of pdfplumber's structure tree
MarkedText = dict[int, str]  # one page's text by marked-content id


class UnreadablePdfError(RuntimeError):
    """The file can't be read as a PDF, or its tags or page order can't be trusted; the message names it."""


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


def _decoration(page: Page) -> str:
    return "".join(str(char["text"]) for char in page.chars if char.get("tag") == ARTIFACT)


def _open(pdf_path: Path, pages: Sequence[int] | None = None) -> PDF:
    try:
        return pdfplumber.open(pdf_path, pages=None if pages is None else list(pages))
    except DAMAGED as error:
        raise _damaged(pdf_path, error) from error


def _damaged(pdf_path: Path, error: Exception) -> UnreadablePdfError:
    return UnreadablePdfError(f"{pdf_path.name}: not a readable PDF ({error})")


def _version(pdf_path: Path) -> tuple[int, int]:
    """What a cached reading is keyed by besides the path: a rewritten file reads afresh."""
    stat = pdf_path.stat()
    return stat.st_size, stat.st_mtime_ns


def _pages_key(pages: Sequence[int] | None) -> tuple[int, ...] | None:
    return None if pages is None else tuple(pages)


@dataclass(frozen=True)
class _Reading:
    """One pass over a file's pages: each page's text and its decoration, and whether the PDF is tagged."""

    texts: tuple[str, ...]
    decorations: tuple[str, ...]
    tagged: bool  # only a tagged PDF promises to mark its decoration


def _read(pdf: PDF) -> _Reading:
    return _Reading(
        texts=tuple(page_text(page) for page in pdf.pages),
        decorations=tuple(_decoration(page) for page in pdf.pages),
        tagged=STRUCTURE_ROOT in pdf.doc.catalog,
    )


@cache
def _reading(pdf_path: Path, _version: tuple[int, int], pages: tuple[int, ...] | None) -> _Reading:
    try:
        with _open(pdf_path, pages) as pdf:  # closing goes through the pages again, so it can fail as well
            return _read(pdf)
    except DAMAGED as error:
        raise _damaged(pdf_path, error) from error


def page_texts(pdf_path: Path, pages: Sequence[int] | None = None) -> list[str]:
    """The text of each page (or of the 1-based `pages` given), in order."""
    return list(_reading(pdf_path, _version(pdf_path), _pages_key(pages)).texts)


@dataclass(frozen=True)
class _Footer:
    """What one page says about itself."""

    position: int
    number: int | None  # N of the "Page N of M" in its decoration
    total: int | None  # M
    in_content: bool  # a tagged PDF prints its own "Page <position> of M" as content: not marked as decoration


def _footer(position: int, decoration: str, content: str, *, tagged: bool) -> _Footer:
    match = PAGE_FOOTER_RE.search(decoration)
    in_content = tagged and any(int(found[1]) == position for found in PAGE_FOOTER_RE.finditer(content))
    if match is None:
        return _Footer(position, None, None, in_content)
    return _Footer(position, int(match[1]), int(match[2]), in_content)


def _footers(pdf_path: Path) -> tuple[_Footer, ...]:
    reading = _reading(pdf_path, _version(pdf_path), None)
    pages = enumerate(zip(reading.decorations, reading.texts, strict=True), start=1)
    return tuple(_footer(n, decoration, text, tagged=reading.tagged) for n, (decoration, text) in pages)


def _footer_problem(footer: _Footer) -> str:
    if footer.in_content:
        return f"page {footer.position}'s page number is not marked as page decoration, so it would mix into the text"
    if footer.number is not None and footer.number != footer.position:
        return (
            f"page {footer.position} is printed 'Page {footer.number} of {footer.total}': pages out of order or missing"
        )
    return ""


def misnumbered_page(pdf_path: Path) -> str:
    """The first page whose footer disagrees with its position, or sits in the text, described; "" when none.

    Pages without a footer make no claim. Pages missing from the end are missing_pages' to find.
    """
    problems = (_footer_problem(footer) for footer in _footers(pdf_path))
    return next((problem for problem in problems if problem), "")


def missing_pages(pdf_path: Path) -> str:
    """When the footers count more (or fewer) pages than the file holds, described; "" when they agree or say nothing.

    Only for the current layout: the city's Jan 27-31 2025 report (older layout) has 32 pages that each say "of 33".
    """
    footers = _footers(pdf_path)
    totals = {footer.total for footer in footers if footer.total is not None}
    if not totals or totals == {len(footers)}:
        return ""
    counted = " or ".join(str(total) for total in sorted(totals))
    return f"the footers count {counted} pages, the file has {len(footers)}: pages are missing or extra"


def _wraps(previous: dict[str, Any], char: dict[str, Any]) -> bool:
    """The character starts a new line, below all of the one before, and not in a word broken at its hyphen."""
    return float(char["top"]) >= float(previous["bottom"]) and not str(previous["text"]).endswith(HYPHEN)


def joined(chars: Iterable[dict[str, Any]]) -> Iterator[str]:
    """The characters' text, with a blank where a line wraps: some programs print none there."""
    previous: dict[str, Any] | None = None
    for char in chars:
        if previous is not None and _wraps(previous, char):
            yield " "
        yield str(char["text"])
        previous = char


def _marked_text(pdf: PDF, page_number: int, cache_by_page: dict[int, MarkedText]) -> MarkedText:
    """A page's text by marked-content id: the link from the structure tree's elements to the characters they hold."""
    if page_number in cache_by_page:
        return cache_by_page[page_number]
    chars: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for char in pdf.pages[page_number - 1].chars:
        mcid = char.get("mcid")
        if mcid is not None:
            chars[int(mcid)].append(char)
    text: MarkedText = defaultdict(str, {mcid: "".join(joined(found)) for mcid, found in chars.items()})
    cache_by_page[page_number] = text
    return text


class _Cells:
    """Reads a tagged element's text: its marked-content ids on its page, then its children's, in order."""

    def __init__(self, pdf: PDF) -> None:
        self.pdf = pdf
        self.by_page: dict[int, MarkedText] = {}

    def text(self, element: Element, page_number: int | None = None) -> str:
        page_number = element.get("page_number", page_number)
        own = ""
        if page_number is not None and element.get("mcids"):
            marked = _marked_text(self.pdf, int(page_number), self.by_page)
            own = " ".join(marked[mcid] for mcid in element["mcids"])
        parts = [own, *(self.text(child, page_number) for child in element.get("children", []))]
        return " ".join(" ".join(parts).split())


def _first_page(element: Element) -> int | None:
    if "page_number" in element:
        return int(element["page_number"])
    return next((page for child in element.get("children", []) if (page := _first_page(child))), None)


def _row_elements(element: Element) -> Iterator[Element]:
    if element["type"] == TABLE_ROW:
        yield element
        return
    for child in element.get("children", []):
        yield from _row_elements(child)


def _structure(pdf: PDF, pdf_path: Path) -> list[Element]:
    """The whole document's tag tree, read from its root: the per-page reader fails on files other tools re-saved."""
    try:
        return list(pdf.structure_tree)
    except TAG_READER_ERRORS as error:
        msg = f"{pdf_path.name}: its tags could not be read ({type(error).__name__}: {error})"
        raise UnreadablePdfError(msg) from error


def table_rows(pdf_path: Path, pages: Sequence[int]) -> list[list[str]]:
    """Every tagged table row starting on the 1-based `pages`, in order, as its cells' text (an empty cell is "")."""
    return [list(row) for row in _table_rows(pdf_path, _version(pdf_path), tuple(pages))]


@cache
def _table_rows(pdf_path: Path, _version: tuple[int, int], pages: tuple[int, ...]) -> tuple[tuple[str, ...], ...]:
    with _open(pdf_path) as pdf:
        cells = _Cells(pdf)
        rows = (row for element in _structure(pdf, pdf_path) for row in _row_elements(element))
        wanted = (row for row in rows if _first_page(row) in pages)
        return tuple(tuple(cells.text(cell) for cell in row.get("children", [])) for row in wanted)
