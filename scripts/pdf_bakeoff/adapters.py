# Copyright (c) 2026 nm_health contributors
"""Read PDFs with one tool and save what it saw in one common shape, so every tool is scored by the same reader.

    <tool's python> scripts/pdf_bakeoff/adapters.py TOOL OUT_DIR [--pages N] FILE.pdf...

Each PDF gives OUT_DIR/TOOL/<stem>.json: {"seconds", "error", "pages": [[line, ...], ...]}, a line being a list of
cells [text, x0, x1]. A tool that finds words gives real positions; one that finds table rows gives column numbers.
How to install each tool and run the lot: docs/pdf-reading.md#run-it-again
"""

import argparse
import json
import os
import re
import subprocess
import tempfile
import time
from collections import defaultdict
from collections.abc import Callable, Iterable
from html import unescape
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
Cell = tuple[str, float, float]
Line = list[Cell]
Pages = list[list[Line]]
Word = tuple[str, float, float, float, float]  # text, x0, top, x1, bottom

SAME_LINE = 0.5  # words whose middles differ by less than this share of their height are on one line
CELL_GAP = 0.9  # a gap wider than this share of the text height starts a new cell
TWO_BLANKS = re.compile(r"\S+(?: \S+)*")  # layout text: a cell is words parted by single blanks
TSV_WORD_LEVEL = "5"
TSV_COLUMNS = 12
RENDER_DPI = 200


def lines_from_words(words: Iterable[Word]) -> list[Line]:
    """Words with positions as lines of cells: the same geometry for every tool that only finds words."""
    rows: list[list[Word]] = []
    for word in sorted(words, key=lambda w: ((w[2] + w[4]) / 2, w[1])):
        middle, height = (word[2] + word[4]) / 2, word[4] - word[2]
        last = rows[-1][-1] if rows else None
        if last is not None and abs(middle - (last[2] + last[4]) / 2) < SAME_LINE * height:
            rows[-1].append(word)
        else:
            rows.append([word])
    return [_cells(sorted(row, key=lambda w: w[1])) for row in rows]


def _cells(row: list[Word]) -> Line:
    cells: Line = []
    for text, x0, top, x1, bottom in row:
        if cells and x0 - cells[-1][2] < CELL_GAP * (bottom - top):
            previous = cells.pop()
            cells.append((f"{previous[0]} {text}", previous[1], x1))
        else:
            cells.append((text, x0, x1))
    return cells


def lines_from_layout(text: str) -> list[Line]:
    """Text that keeps columns with blanks: two or more blanks part cells; a cell's position is its column."""
    lines = ([(m[0], float(m.start()), float(m.end())) for m in TWO_BLANKS.finditer(ln)] for ln in text.split("\n"))
    return [line for line in lines if line]


def lines_from_rows(rows: Iterable[Iterable[Any]]) -> list[Line]:
    """Table rows as lines, each cell placed by its column number."""
    out: list[Line] = []
    for row in rows:
        cells = [" ".join(unescape(str(cell or "")).replace("<br>", " ").split()) for cell in row]
        out.append([(cell, float(i), float(i)) for i, cell in enumerate(cells) if cell])
    return [line for line in out if line]


def lines_from_markdown(text: str) -> list[Line]:
    """Markdown or HTML tables as rows; any other line as one cell."""
    out: list[Line] = []
    text = re.sub(r"(?is)<tr[^>]*>(.*?)</tr>", lambda m: "\n" + _html_row(m[1]) + "\n", text)
    for line in (raw.strip() for raw in text.split("\n")):
        if line.startswith("|") and not re.fullmatch(r"[|\s:-]+", line):
            out += lines_from_rows([line.strip("|").split("|")])
        elif line and not line.startswith("|"):
            out.append([(re.sub(r"[*#`]+|<[^>]+>", "", unescape(line)).strip(), 0.0, 0.0)])
    return out


def _html_row(row: str) -> str:
    cells = re.findall(r"(?is)<t[dh][^>]*>(.*?)</t[dh]>", row)
    return "|" + "|".join(re.sub(r"<[^>]+>", " ", c).replace("\n", " ").replace("|", "/") for c in cells) + "|"


def _run(*command: str | Path) -> str:
    return subprocess.run([str(c) for c in command], check=True, capture_output=True, text=True).stdout


def _limit(pages: int | None) -> list[str]:
    return [] if pages is None else ["-l", str(pages)]


# ---------- Text and position ----------


def pdfplumber_words(pdf: Path, pages: int | None) -> Pages:
    """Pdfplumber's words."""
    import pdfplumber

    with pdfplumber.open(pdf) as doc:
        return [
            lines_from_words((w["text"], w["x0"], w["top"], w["x1"], w["bottom"]) for w in page.extract_words())
            for page in doc.pages[:pages]
        ]


def pdfminer_lines(pdf: Path, pages: int | None) -> Pages:
    """pdfminer.six's own layout analysis: text lines with boxes."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LTTextContainer, LTTextLine

    def words(page: Any) -> Iterable[Word]:
        for box in (item for item in page if isinstance(item, LTTextContainer)):
            for line in (item for item in box if isinstance(item, LTTextLine)):
                yield line.get_text().strip(), line.x0, page.height - line.y1, line.x1, page.height - line.y0

    return [lines_from_words(w for w in words(page) if w[0]) for page in extract_pages(pdf, maxpages=pages or 0)]


def pypdf_layout(pdf: Path, pages: int | None) -> Pages:
    """Pypdf's layout mode."""
    import pypdf

    reader = pypdf.PdfReader(pdf)
    return [lines_from_layout(p.extract_text(extraction_mode="layout")) for p in reader.pages[:pages]]


def pypdf_plain(pdf: Path, pages: int | None) -> Pages:
    """Pypdf's default mode."""
    import pypdf

    return [lines_from_layout(page.extract_text()) for page in pypdf.PdfReader(pdf).pages[:pages]]


def pymupdf_words(pdf: Path, pages: int | None) -> Pages:
    """PyMuPDF's words."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        return [
            lines_from_words((w[4], w[0], w[1], w[2], w[3]) for w in doc[n].get_text("words"))
            for n in range(min(pages or doc.page_count, doc.page_count))
        ]


def pdfium_words(pdf: Path, pages: int | None) -> Pages:
    """PDFium's characters with boxes, through pypdfium2, split into words at its own blanks."""
    import pypdfium2

    doc, out = pypdfium2.PdfDocument(pdf), []
    for number in range(min(pages or len(doc), len(doc))):
        page, words = doc[number], []
        text, height = page.get_textpage(), page.get_height()
        whole = text.get_text_range()
        for found in re.finditer(r"\S+", whole):
            boxes = [text.get_charbox(n, loose=True) for n in range(*found.span()) if n < text.count_chars()]
            left, bottom, right, top = (
                pick(side) for pick, side in zip((min, min, max, max), zip(*boxes, strict=True), strict=True)
            )
            words.append((found[0], left, height - top, right, height - bottom))
        out.append(lines_from_words(words))
    return out


def poppler_layout(pdf: Path, pages: int | None) -> Pages:
    """Pdftotext -layout."""
    return [lines_from_layout(t) for t in _run("pdftotext", "-layout", *_limit(pages), pdf, "-").split("\f")[:-1]]


def poppler_bbox(pdf: Path, pages: int | None) -> Pages:
    """Pdftotext -bbox-layout: words with boxes, as XML."""
    text = _run("pdftotext", "-bbox-layout", *_limit(pages), pdf, "-")
    out = []
    for page in re.findall(r"(?s)<page .*?</page>", text):
        found = re.findall(
            r'<word xMin="([\d.-]+)" yMin="([\d.-]+)" xMax="([\d.-]+)" yMax="([\d.-]+)">(.*?)</word>', page
        )
        out.append(lines_from_words((unescape(w), float(a), float(b), float(c), float(d)) for a, b, c, d, w in found))
    return out


def poppler_tsv(pdf: Path, pages: int | None) -> Pages:
    """Pdftotext -tsv: words with boxes, as a table."""
    by_page: dict[int, list[Word]] = defaultdict(list)
    for line in _run("pdftotext", "-tsv", *_limit(pages), pdf, "-").splitlines()[1:]:
        row = line.split("\t")
        if len(row) == TSV_COLUMNS and row[0] == TSV_WORD_LEVEL:
            left, top, width, height = map(float, row[6:10])
            by_page[int(row[1])].append((row[11], left, top, left + width, top + height))
    return [lines_from_words(by_page[n]) for n in sorted(by_page)]


def poppler_xml(pdf: Path, pages: int | None) -> Pages:
    """Pdftohtml -xml: text runs with boxes."""
    text = _run("pdftohtml", "-xml", "-stdout", "-i", *_limit(pages), pdf)
    out = []
    for page in re.findall(r"(?s)<page .*?</page>", text):
        runs = re.findall(
            r'<text top="(-?\d+)" left="(-?\d+)" width="(-?\d+)" height="(-?\d+)"[^>]*>(.*?)</text>', page
        )
        words = (
            (re.sub(r"<[^>]+>", "", unescape(t)).strip(), float(x), float(y), float(x) + float(w), float(y) + float(h))
            for y, x, w, h, t in runs
        )
        out.append(lines_from_words(w for w in words if w[0]))
    return out


def pdfjs_items(pdf: Path, pages: int | None) -> Pages:
    """pdf.js text items (Node; PDFJS_DIR holds node_modules/pdfjs-dist)."""
    found = json.loads(_run("node", HERE / "pdfjs_items.mjs", os.environ["PDFJS_DIR"], pdf, str(pages or 0)))
    return [lines_from_words(tuple(w) for w in page) for page in found]


def pdfbox_text(pdf: Path, pages: int | None) -> Pages:
    """Apache PDFBox's text export, sorted by position (PDFBOX_JAR is pdfbox-app-*.jar)."""
    return _java_text(pdf, pages, "-sort")


def pdfbox_unsorted(pdf: Path, pages: int | None) -> Pages:
    """Apache PDFBox's text export in the order the file draws it."""
    return _java_text(pdf, pages)


def _java_text(pdf: Path, pages: int | None, *options: str) -> Pages:
    end = [] if pages is None else [f"-endPage={pages}"]
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "out.html"
        _run("java", "-jar", os.environ["PDFBOX_JAR"], "export:text", "-html", *options, *end, f"-i={pdf}", f"-o={out}")
        text = out.read_text(encoding="utf-8")
    parts = re.split(r"<div style=\"page-break-before[^>]*>", text)[1:]
    return [
        [[(ln.strip(), 0.0, 0.0)] for ln in unescape(re.sub(r"<[^>]+>", "", p)).split("\n") if ln.strip()]
        for p in parts
    ]


def tika_text(pdf: Path, _pages: int | None) -> Pages:
    """Apache Tika's text (TIKA_JAR is tika-app-*.jar)."""
    text = _run("java", "-jar", os.environ["TIKA_JAR"], "--xml", pdf)
    parts = re.findall(r'(?s)<div class="page">(.*?)</div>', text)
    return [
        [[(ln.strip(), 0.0, 0.0)] for ln in unescape(re.sub(r"<[^>]+>", "", p)).split("\n") if ln.strip()]
        for p in parts
    ]


# ---------- The PDF's own tags ----------


def pdfplumber_tags(pdf: Path, pages: int | None) -> Pages:
    """The project's own reader: tagged table rows (all as one page: the tree is read once)."""
    from nm_health.ingest.pdf_pages import page_texts, table_rows

    count = pages or len(page_texts(pdf))
    return [lines_from_rows(table_rows(pdf, range(1, count + 1)))]


def poppler_tags(pdf: Path, _pages: int | None) -> Pages:
    """Pdfinfo -struct-text: the tag tree with its text (no page numbers, so all rows come as one page)."""
    rows: list[list[str]] = []
    indent = 0
    for line in _run("pdfinfo", "-struct-text", pdf).splitlines():
        depth, body = len(line) - len(line.lstrip()), line.strip()
        if body.startswith("TR"):
            rows.append([])
            indent = depth
        elif rows and depth <= indent and not body.startswith('"'):
            indent = -1  # left the row
        elif rows and indent >= 0 and body.startswith(("TD", "TH")):
            rows[-1].append("")
        elif rows and rows[-1] and indent >= 0 and body.startswith('"'):
            rows[-1][-1] += " " + body.strip('"')
    return [lines_from_rows(rows)]


def pdfium_tags(pdf: Path, pages: int | None) -> Pages:
    """PDFium's structure API, through pypdfium2's raw bindings."""
    from pdfium_tags import table_rows as rows

    return [lines_from_rows(page) for page in rows(pdf, pages)]


def pdfbox_tags(pdf: Path, _pages: int | None) -> Pages:
    """PDFBox's structure tree joined to its marked-content text (Tags.java)."""
    text = _run("java", "-cp", os.environ["PDFBOX_JAR"], HERE / "Tags.java", pdf)
    return [lines_from_rows(json.loads(line) for line in text.splitlines() if line.startswith("["))]


# ---------- Table finders ----------


def pdfplumber_tables(pdf: Path, pages: int | None) -> Pages:
    """Pdfplumber's extract_tables (ruling lines)."""
    import pdfplumber

    with pdfplumber.open(pdf) as doc:
        return [lines_from_rows(r for t in page.extract_tables() for r in t) for page in doc.pages[:pages]]


def pymupdf_tables(pdf: Path, pages: int | None) -> Pages:
    """PyMuPDF's find_tables."""
    import pymupdf

    with pymupdf.open(pdf) as doc:
        count = min(pages or doc.page_count, doc.page_count)
        return [lines_from_rows(r for t in doc[n].find_tables().tables for r in t.extract()) for n in range(count)]


def _camelot(flavor: str) -> Callable[[Path, int | None], Pages]:
    def read(pdf: Path, pages: int | None) -> Pages:
        import camelot

        tables = camelot.read_pdf(str(pdf), pages=f"1-{pages}" if pages else "all", flavor=flavor)
        by_page: dict[int, list[Line]] = defaultdict(list)
        for table in tables:
            by_page[table.page] += lines_from_rows(table.df.values.tolist())
        return [by_page[n] for n in range(1, max(by_page, default=0) + 1)]

    return read


def _tabula(mode: str) -> Callable[[Path, int | None], Pages]:
    def read(pdf: Path, pages: int | None) -> Pages:
        """tabula-java's own command (TABULA_JAR; tabula-py carries one)."""
        span = f"1-{pages}" if pages else "all"
        tables = json.loads(_run("java", "-jar", os.environ["TABULA_JAR"], "-f", "JSON", "-p", span, mode, pdf))
        return [[line for t in tables for line in lines_from_rows([c["text"] for c in r] for r in t["data"])]]

    return read


# ---------- Newer all-in-one tools ----------


def pymupdf4llm_markdown(pdf: Path, pages: int | None) -> Pages:
    """PyMuPDF4LLM's Markdown."""
    import pymupdf
    import pymupdf4llm

    count = pymupdf.open(pdf).page_count
    chunks = pymupdf4llm.to_markdown(str(pdf), pages=list(range(min(pages or count, count))), page_chunks=True)
    return [lines_from_markdown(chunk["text"]) for chunk in chunks]


def liteparse_markdown(pdf: Path, pages: int | None) -> Pages:
    """LiteParse's Markdown, without its OCR."""
    from liteparse import LiteParse

    options = {"max_pages": pages} if pages else {}
    parsed = LiteParse(ocr_enabled=False, output_format="markdown", quiet=True, **options).parse(str(pdf))
    return [lines_from_markdown(page.markdown or page.text) for page in parsed.pages]


def pdf_inspector_markdown(pdf: Path, pages: int | None) -> Pages:
    """Firecrawl's pdf-inspector, as Markdown."""
    import pdf_inspector

    return [lines_from_markdown(page.markdown) for page in pdf_inspector.extract_pages_markdown(str(pdf)).pages[:pages]]


def _opendataloader(*, tags: bool) -> Callable[[Path, int | None], Pages]:
    def read(pdf: Path, pages: int | None) -> Pages:
        """OpenDataLoader's local mode, as Markdown; with `tags`, from the PDF's own structure tree."""
        import opendataloader_pdf

        mark = "@@PAGE@@"
        with tempfile.TemporaryDirectory() as folder:
            opendataloader_pdf.convert(
                str(pdf),
                output_dir=folder,
                format="markdown",
                use_struct_tree=tags,
                quiet=True,
                pages=f"1-{pages}" if pages else None,
                markdown_page_separator=mark,
            )
            text = next(Path(folder).glob("*.md")).read_text(encoding="utf-8")
        return [lines_from_markdown(part) for part in text.split(mark)[1:]]

    return read


def img2table_rows(pdf: Path, pages: int | None) -> Pages:
    """img2table: tables found in the page's picture, text taken from the PDF."""
    from img2table.document import PDF

    found = PDF(str(pdf), pages=list(range(pages)) if pages else None).extract_tables(borderless_tables=False)
    return [lines_from_rows(r for t in found[number] for r in t.df.to_numpy().tolist()) for number in sorted(found)]


# ---------- OCR: the page as a picture ----------


def _images(pdf: Path, pages: int | None, folder: Path) -> list[Path]:
    _run("pdftoppm", "-r", str(RENDER_DPI), "-png", *_limit(pages), pdf, folder / "page")
    return sorted(folder.glob("page*.png"))


def tesseract(pdf: Path, pages: int | None) -> Pages:
    """Tesseract's words, on the page drawn at 200 dpi (what OCRmyPDF runs)."""
    out = []
    with tempfile.TemporaryDirectory() as folder:
        for image in _images(pdf, pages, Path(folder)):
            rows = [ln.split("\t") for ln in _run("tesseract", image, "-", "--psm", "4", "tsv").splitlines()[1:]]
            boxes = [(r[11], *map(float, r[6:10])) for r in rows if len(r) == TSV_COLUMNS and r[11].strip()]
            out.append(lines_from_words((t, x, y, x + w, y + h) for t, x, y, w, h in boxes))
    return out


def ocrmypdf_text(pdf: Path, pages: int | None) -> Pages:
    """OCRmyPDF adds a text layer to a scan; pdftotext then reads it."""
    import ocrmypdf

    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "ocr.pdf"
        ocrmypdf.ocr(
            pdf, out, force_ocr=True, progress_bar=False, output_type="pdf", pages=f"1-{pages}" if pages else None
        )
        return poppler_bbox(out, pages)


def apple_vision(pdf: Path, pages: int | None) -> Pages:
    """MacOS's Vision text recognizer, through ocrmac."""
    from ocrmac import ocrmac
    from PIL import Image

    out = []
    with tempfile.TemporaryDirectory() as folder:
        for image in _images(pdf, pages, Path(folder)):
            width, height = Image.open(image).size
            found = ocrmac.OCR(str(image), recognition_level="accurate").recognize()
            out.append(
                lines_from_words(
                    (t, x * width, (1 - y - h) * height, (x + w) * width, (1 - y) * height)
                    for t, _c, (x, y, w, h) in found
                )
            )
    return out


def rapidocr(pdf: Path, pages: int | None) -> Pages:
    """PaddleOCR's models run by RapidOCR (ONNX)."""
    from rapidocr import RapidOCR

    engine, out = RapidOCR(), []
    with tempfile.TemporaryDirectory() as folder:
        for image in _images(pdf, pages, Path(folder)):
            found = engine(str(image))
            pairs = zip(found.txts or (), found.boxes if found.boxes is not None else (), strict=True)
            out.append(
                lines_from_words((t, float(b[0][0]), float(b[0][1]), float(b[2][0]), float(b[2][1])) for t, b in pairs)
            )
    return out


def paddleocr(pdf: Path, pages: int | None) -> Pages:
    """PaddleOCR's PP-StructureV3 pipeline: layout, tables and text, as Markdown."""
    from paddleocr import PPStructureV3

    engine, out = PPStructureV3(use_doc_orientation_classify=False, use_doc_unwarping=False), []
    with tempfile.TemporaryDirectory() as folder:
        for image in _images(pdf, pages, Path(folder)):
            found = engine.predict(str(image))
            out.append([line for page in found for line in lines_from_markdown(page.markdown["markdown_texts"])])
    return out


# ---------- Layout models ----------


def docling(pdf: Path, pages: int | None) -> Pages:
    """Docling, default pipeline: layout and table models over the PDF's text; tables as its own grid of cells."""
    from docling.document_converter import DocumentConverter

    span = {"page_range": (1, pages)} if pages else {}
    doc = DocumentConverter().convert(pdf, **span).document
    by_page: dict[int, list[Line]] = defaultdict(list)
    for item, _level in doc.iterate_items():
        page = item.prov[0].page_no if getattr(item, "prov", None) else 1
        table = getattr(item, "data", None)
        if table is not None and hasattr(table, "grid"):
            by_page[page] += lines_from_rows([cell.text for cell in row] for row in table.grid)
        elif getattr(item, "text", ""):
            by_page[page].append([(item.text, 0.0, 0.0)])
    return [by_page[number] for number in sorted(by_page)]


def marker(pdf: Path, pages: int | None) -> Pages:
    """Marker, default models, as Markdown."""
    with tempfile.TemporaryDirectory() as folder:
        span = ["--page_range", f"0-{pages - 1}"] if pages else []
        _run(_beside("marker_single"), pdf, "--output_dir", folder, "--paginate_output", *span)
        text = next(Path(folder).rglob("*.md")).read_text(encoding="utf-8")
    return [lines_from_markdown(part) for part in re.split(r"\{\d+\}-{10,}", text)[1:]]


def mineru(pdf: Path, pages: int | None) -> Pages:
    """MinerU's basic tier through its offline batch command, as Markdown (its server and --remote are not used)."""
    with tempfile.TemporaryDirectory() as folder:
        span = ["-p", f"1-{pages}"] if pages else []
        _run(_beside("mineru-kit"), "parse", pdf, "-o", folder, "--tier", "basic", *span)
        text = next(Path(folder).rglob("*.md")).read_text(encoding="utf-8")
    return [lines_from_markdown(text)]


def unstructured(pdf: Path, _pages: int | None) -> Pages:
    """Unstructured's hi_res strategy: elements, tables as HTML."""
    from unstructured.partition.pdf import partition_pdf

    by_page: dict[int, list[Line]] = defaultdict(list)
    for element in partition_pdf(str(pdf), strategy="hi_res", infer_table_structure=True):
        text = getattr(element.metadata, "text_as_html", None) or element.text
        by_page[element.metadata.page_number or 1] += lines_from_markdown(text)
    return [by_page[number] for number in sorted(by_page)]


def _beside(command: str) -> Path:
    import sys

    return Path(sys.executable).parent / command


TOOLS: dict[str, Callable[[Path, int | None], Pages]] = {
    "pdfplumber": pdfplumber_words,
    "pdfminer": pdfminer_lines,
    "pypdf-layout": pypdf_layout,
    "pypdf-plain": pypdf_plain,
    "pymupdf": pymupdf_words,
    "pdfium": pdfium_words,
    "poppler-layout": poppler_layout,
    "poppler-bbox": poppler_bbox,
    "poppler-tsv": poppler_tsv,
    "poppler-xml": poppler_xml,
    "pdfjs": pdfjs_items,
    "pdfbox": pdfbox_text,
    "pdfbox-unsorted": pdfbox_unsorted,
    "tika": tika_text,
    "tags-pdfplumber": pdfplumber_tags,
    "tags-poppler": poppler_tags,
    "tags-pdfium": pdfium_tags,
    "tags-pdfbox": pdfbox_tags,
    "tables-pdfplumber": pdfplumber_tables,
    "tables-pymupdf": pymupdf_tables,
    **{f"tables-camelot-{flavor}": _camelot(flavor) for flavor in ("lattice", "stream", "network", "hybrid")},
    **{f"tables-tabula-{mode}": _tabula(f"--{mode}") for mode in ("lattice", "stream")},
    "new-pymupdf4llm": pymupdf4llm_markdown,
    "new-liteparse": liteparse_markdown,
    "new-pdf-inspector": pdf_inspector_markdown,
    "new-opendataloader": _opendataloader(tags=False),
    "tags-opendataloader": _opendataloader(tags=True),
    "tables-img2table": img2table_rows,
    "ocr-tesseract": tesseract,
    "ocr-ocrmypdf": ocrmypdf_text,
    "ocr-apple": apple_vision,
    "ocr-rapidocr": rapidocr,
    "ocr-paddle": paddleocr,
    "model-docling": docling,
    "model-marker": marker,
    "model-mineru": mineru,
    "model-unstructured": unstructured,
}


def read_one(tool: str, pdf: Path, pages: int | None) -> dict[str, Any]:
    """One PDF read by one tool, timed; whatever the tool raises is the result, since crashing is part of the score."""
    start = time.perf_counter()
    try:
        found, error = TOOLS[tool](pdf, pages), ""
    except (Exception, SystemExit) as problem:  # noqa: BLE001 - 35 tools' own error types; recorded, not hidden
        detail = getattr(problem, "stderr", None) or problem
        found, error = [], f"{type(problem).__name__}: {str(detail)[-300:]}"
    return {"seconds": round(time.perf_counter() - start, 2), "error": error, "pages": found}


def main() -> None:
    """Read each PDF named on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool", choices=TOOLS)
    parser.add_argument("out", type=Path)
    parser.add_argument("pdfs", type=Path, nargs="+")
    parser.add_argument("--pages", type=int, help="only the first N pages")
    args = parser.parse_args()
    folder = args.out / args.tool
    folder.mkdir(parents=True, exist_ok=True)
    for pdf in args.pdfs:
        result = read_one(args.tool, pdf.resolve(), args.pages)
        (folder / f"{pdf.stem}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        print(args.tool, pdf.stem, result["seconds"], result["error"][:120].replace("\n", " "), flush=True)  # noqa: T201


if __name__ == "__main__":
    main()
