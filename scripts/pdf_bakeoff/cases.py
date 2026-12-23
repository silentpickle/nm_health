# Copyright (c) 2026 nm_health contributors
"""Make the test PDFs that aren't in the archive: reports printed with the next surprise, and damaged copies.

    uv run python scripts/pdf_bakeoff/cases.py OUT_DIR CHROME

OUT_DIR/surprises/<case>.pdf is a small summary table printed by headless Chrome (which tags its tables), with
OUT_DIR/surprises/<case>.json saying what a right reading gives. OUT_DIR/damaged/*.pdf are the copies the fault tests
make. The rows are real ones; the surprises were fixed before any reader was run on them.
"""

import json
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from html import escape
from pathlib import Path

import pypdf
import pypdfium2
from pypdf.generic import NameObject

from tests.test_fault_injection import FAULTS

COLUMNS = ("Inspection Date", "Inspection ID Number", "Inspection Type", "Inspection Status", "Page #")
SCAN_SCALE = 200 / 72  # 200 dpi
ROUTINE, FOLLOW_UP = "Routine Food Establishment Inspection", "Corrective Action Compliance"
OK, FAIL, SHUT = "Approved", "Unsatisfactory Re-Inspection required", "Closure Re-Inspection Required"
STYLE = """
@page { size: letter; margin: 0.5in 0.4in; @bottom-right { content: "Page " counter(page) " of " counter(pages);
  font: 9px Arial } }
body { font: 11px Arial; margin: 0 } table { width: 100%; border-collapse: collapse }
td { border: 1px solid #000; padding: 1px 4px; text-align: center }
td.place { background: #000; color: #fff; font-weight: bold; font-size: 13px; text-align: left }
td.permit { font-weight: bold; text-align: left } tr.columns td { background: #ddd }
"""


@dataclass(frozen=True)
class Place:
    """One place's block in the table."""

    name: str
    address: str
    permit: str
    visits: tuple[tuple[str, ...], ...]  # date, id, type, status, page
    joiner: str = " - "


@dataclass(frozen=True)
class Report:
    """A table to print, and how."""

    places: tuple[Place, ...]
    columns: tuple[str, ...] = COLUMNS
    style: str = ""
    headerless: frozenset[int] = frozenset()  # places printed without their column-header row
    split_place: bool = False  # the address on a row of its own
    extra: dict[str, str] = field(default_factory=dict)  # a new column's title -> its value


BASE = Report(
    (
        Place(
            "ACAPULCO TACO",
            "840 SAN MATEO BLVD SE",
            "PT0044385",
            (("12/17/2026", "RT-FOODEST-1001-2026", ROUTINE, OK, "3"),),
        ),
        Place(
            "CHENS CHINESE REST INC",
            "235 JUAN TABO BLVD NE",
            "PT0044386",
            (
                ("12/17/2026", "CAC-Food-1002-2026", FOLLOW_UP, FAIL, "4"),
                ("12/15/2026", "RT-FOODEST-1003-2026", ROUTINE, SHUT, "4"),
            ),
        ),
        Place(
            "DOLLAR TREE #8312",
            "6200 COORS BLVD NW, 115-F",
            "PT0155641",
            (("12/18/2026", "RT-RET-1004-2026", ROUTINE, OK, "6"),),
        ),
        Place(
            "GENGHIS GRILL",
            "2100 LOUISIANA BLVD NE, 203",
            "FOODEST-2025-006712",
            (("12/15/2026", "RT-FOODEST-1005-2025", ROUTINE, SHUT, "7"),),
        ),
        Place(
            "STRIPES BURRITO CO",
            "2505 WYOMING BLVD NE",
            "PT0158742",
            (("12/16/2026", "RT-FOODEST-1006-2026", ROUTINE, OK, "8"),),
        ),
        Place(
            "THAI CUISINE II LLC",
            "4201 CENTRAL AVE NE",
            "PT0105939",
            (("12/14/2026", "RT-FOODEST-1007-2026", ROUTINE, OK, "9"),),
        ),
    )
)


def _renamed(*names: str) -> Report:
    pairs = zip(names, BASE.places, strict=False)
    return replace(BASE, places=tuple(replace(place, name=name) for name, place in pairs))


def _joined(*joiners: str) -> Report:
    pairs = zip(joiners, BASE.places, strict=False)
    return replace(BASE, places=tuple(replace(place, joiner=joiner) for joiner, place in pairs))


def _blanked(column: int) -> Report:
    visits = [tuple(tuple("" if n == column else c for n, c in enumerate(v)) for v in p.visits) for p in BASE.places]
    return replace(BASE, places=tuple(replace(p, visits=v) for p, v in zip(BASE.places, visits, strict=True)))


SURPRISES: dict[str, Report] = {
    "V1_plain_table": BASE,
    "V2_dash_spacing": _joined("- ", " -", "-", "  -  ", " - ", "- "),
    "V3_dash_kinds": _joined(" – ", " — ", "– ", "—", " - ", " – "),  # noqa: RUF001 - the dashes under test
    "V4_curly_quotes": _renamed("PAPA JOHN’S PIZZA", "“THE GRILL”", "LET’S EAT", "JOE`S", "O‘NEILLS", "CAFÉ PARÍS"),  # noqa: RUF001 - the quotes under test
    "V5_brackets_symbols": _renamed(
        "(CHARLEYS) C AND G LLC", "TACOS [NORTH]", "A&B / C+D", "50% OFF!", "CAFE @ 5TH", "EL NIÑO *NEW*"
    ),
    "V6_numbers_hyphens": _renamed(
        "7-ELEVEN #3", "7 - ELEVEN", "158-159 TABASCO", "NMR - 4th ST, LLC", "505", "A-1 WOK - EAST"
    ),
    "V7_page_blank": _blanked(4),
    "V8_type_blank": _blanked(2),
    "V9_wrapped_cells": replace(BASE, style="table { width: 62% } td { font-size: 12px }"),
    "V10_wrapped_places": replace(
        BASE, style="table { width: 48% } td { font-size: 9px } td.place { font-size: 24px }"
    ),
    "V11_column_inserted": replace(BASE, extra={"Score": "92"}),
    "V12_columns_reordered": replace(BASE, columns=(*COLUMNS[:2], COLUMNS[3], COLUMNS[2], COLUMNS[4])),
    "V13_footer_between": replace(
        BASE, style="td.place { height: 3.1in; vertical-align: bottom } tr.columns { break-before: page }"
    ),
    "V14_header_missing": replace(BASE, headerless=frozenset({2, 4})),
    "V15_no_borders": replace(BASE, style="td, td.place { border: 0; background: none; color: #000 }"),
    "V16_address_below": replace(BASE, split_place=True),
}


def _row(kind: str, cells: list[str], span: int = 1) -> str:
    inner = "".join(f'<td class="{kind}" colspan="{span}">{escape(cell)}</td>' for cell in cells)
    return f'<tr class="{kind}">{inner}</tr>'


def _block(report: Report, index: int, place: Place) -> str:
    titles = [*report.columns[:3], *report.extra, *report.columns[3:]]
    width = len(titles)
    heading = [place.name, place.address] if report.split_place else [f"{place.name}{place.joiner}{place.address}"]
    rows = [_row("place", [text], width) for text in heading]
    if index not in report.headerless:
        rows.append(_row("columns", titles))
    rows.append(_row("permit", [f"Food Establishment (Permit # - {place.permit}) - Operational Status - Open"], width))
    for visit in place.visits:
        value = {**dict(zip(COLUMNS, visit, strict=True)), **report.extra}
        rows.append(_row("visit", [value[title] for title in titles]))
    return "".join(rows)


def html(report: Report) -> str:
    """The page Chrome prints."""
    body = "".join(_block(report, index, place) for index, place in enumerate(report.places))
    return f"<!doctype html><meta charset=utf-8><style>{STYLE}{report.style}</style><p>Summary Table</p><table>{body}</table>"


def truth(report: Report) -> list[dict[str, str]]:
    """What a right reading gives, one entry per inspection."""
    keys = ("date", "id", "type", "status", "page")
    return [
        {"name": p.name, "address": p.address, "permit": p.permit, **dict(zip(keys, visit, strict=True))}
        for p in report.places
        for visit in p.visits
    ]


def _print(chrome: str, source: Path, out: Path) -> None:
    options = ["--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={out}"]
    subprocess.run([chrome, *options, source.as_uri()], check=True, capture_output=True)


def _untagged(source: Path, out: Path) -> None:
    writer = pypdf.PdfWriter(clone_from=pypdf.PdfReader(source))
    for key in ("/StructTreeRoot", "/MarkInfo"):
        writer.root_object.pop(NameObject(key), None)
    writer.write(out)


def _scanned(source: Path, out: Path) -> None:
    images = [page.render(scale=SCAN_SCALE).to_pil().convert("RGB") for page in pypdfium2.PdfDocument(source)]
    images[0].save(out, format="PDF", save_all=True, append_images=images[1:], resolution=SCAN_SCALE * 72)


COPIES: dict[str, Callable[[Path, Path], None]] = {"V17_tags_missing": _untagged, "V18_scanned_page": _scanned}


def main() -> None:
    """Write every case."""
    out, chrome = Path(sys.argv[1]).resolve(), sys.argv[2]
    surprises, damaged = out / "surprises", out / "damaged"
    surprises.mkdir(parents=True, exist_ok=True)
    damaged.mkdir(exist_ok=True)
    for name, report in SURPRISES.items():
        page = surprises / f"{name}.html"
        page.write_text(html(report), encoding="utf-8")
        _print(chrome, page, surprises / f"{name}.pdf")
        (surprises / f"{name}.json").write_text(json.dumps(truth(report), ensure_ascii=False), encoding="utf-8")
    for name, copy in COPIES.items():
        copy(surprises / "V1_plain_table.pdf", surprises / f"{name}.pdf")
        (surprises / f"{name}.json").write_text(json.dumps(truth(BASE)), encoding="utf-8")
    for name, damage, _expected in FAULTS:
        data = damage()
        if data is not None:
            (damaged / f"{name}.pdf").write_bytes(data)


if __name__ == "__main__":
    main()
