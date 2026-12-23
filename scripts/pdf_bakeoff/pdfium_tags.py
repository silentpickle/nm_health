# Copyright (c) 2026 nm_health contributors
"""Tagged table rows through PDFium's C structure API (pypdfium2.raw): what a caller has to write to use it."""

import ctypes
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pypdfium2
import pypdfium2.raw as pdfium

UTF16_BYTES = 2


def _kind(element: Any) -> str:
    size = pdfium.FPDF_StructElement_GetType(element, None, 0)
    buffer = ctypes.create_string_buffer(size)
    pdfium.FPDF_StructElement_GetType(element, buffer, size)
    return buffer.raw.decode("utf-16-le").rstrip("\0")


def _children(element: Any) -> Iterator[Any]:
    for index in range(pdfium.FPDF_StructElement_CountChildren(element)):
        child = pdfium.FPDF_StructElement_GetChildAtIndex(element, index)
        if child:
            yield child


def _text(element: Any, marked: dict[int, str]) -> str:
    ids = (
        pdfium.FPDF_StructElement_GetMarkedContentIdAtIndex(element, index)
        for index in range(pdfium.FPDF_StructElement_GetMarkedContentIdCount(element))
    )
    own = [marked[found] for found in ids if found >= 0]
    return " ".join([*own, *(_text(child, marked) for child in _children(element))])


def _object_text(item: Any, page_text: Any) -> str:
    size = pdfium.FPDFTextObj_GetText(item, page_text, None, 0)
    buffer = (ctypes.c_ushort * (size // UTF16_BYTES + 1))()
    pdfium.FPDFTextObj_GetText(item, page_text, buffer, size)
    return bytes(buffer).decode("utf-16-le").split("\0")[0]


def _marked(page: Any) -> dict[int, str]:
    text: dict[int, str] = defaultdict(str)
    page_text = page.get_textpage()
    for index in range(pdfium.FPDFPage_CountObjects(page)):
        item = pdfium.FPDFPage_GetObject(page, index)
        if pdfium.FPDFPageObj_GetType(item) == pdfium.FPDF_PAGEOBJ_TEXT:
            text[pdfium.FPDFPageObj_GetMarkedContentID(item)] += _object_text(item, page_text)
    return text


def _rows(element: Any, marked: dict[int, str]) -> Iterator[list[str]]:
    if _kind(element) == "TR":
        yield [_text(cell, marked) for cell in _children(element)]
        return
    for child in _children(element):
        yield from _rows(child, marked)


def table_rows(pdf: Path, pages: int | None) -> list[list[list[str]]]:
    """Each page's tagged rows as cell strings."""
    doc, out = pypdfium2.PdfDocument(pdf), []
    for number in range(min(pages or len(doc), len(doc))):
        page = doc[number]
        marked, tree = _marked(page), pdfium.FPDF_StructTree_GetForPage(page)
        count = pdfium.FPDF_StructTree_CountChildren(tree)
        tops = (pdfium.FPDF_StructTree_GetChildAtIndex(tree, index) for index in range(count))
        out.append([row for top in tops if top for row in _rows(top, marked)])
        pdfium.FPDF_StructTree_Close(tree)
    return out
