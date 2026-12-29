# Copyright (c) 2026 nm_health contributors
"""Baltimore City's food closings: this year's table on the health department's page, older years' tables in PDFs."""

import io
import json
import re
import sys
from calendar import DECEMBER, monthrange
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from functools import partial
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import pdfplumber
from lxml.html import HtmlElement
from pdfplumber.page import Page as PdfPage
from pdfplumber.utils.text import extract_text

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, slugged
from nm_health.agencies.forms import Page, WrongPageError, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, Doors, Meaning, State, status_table

URL = (
    "https://www.baltimorecity.gov/health/our-work/permits-regulations/public-health/recent-food-establishment-closures"
)
PDF_HOST = "s3.amazonaws.com"  # where the current PDFs are; the city's robots.txt bars the old /media/ ones
PAUSE_SECONDS = 2.0
CITY = "Baltimore"
LISTS = "closures"
CAPTION = re.compile(r"\b(20\d\d) Food Closures")
ZIP_AT_END = re.compile(r"^(.*?),?\s*(\d{5})$")
US_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
WRAPPED_HYPHEN = re.compile(r"(?<=\S)-\n")  # "3307-" and "09" on two lines are one number
PAGE_HEADINGS = ["Name", "Address", "Reason for Closure", "Date of Closure", "Date Approved to Re-open"]
PDF_HEADINGS = ["Trade Name", "St #", "Dir", "Street Name", "Zip", "Reason for Closure", "Closure Date"]
PDF_HEADINGS += ["Approved to Re-open"]
MOST_UNDATED = 5  # closings of one list without a believable date before the list is doubted
CLOSING, REOPENING = "Closed", "Approved to re-open"
STATUSES = status_table({CLOSING: CLOSED, REOPENING: Meaning(State.NO_GRADE, Doors.OPEN)})
REOPEN_COLUMN = "Date Approved to Re-open"
Session = forms.Session[Page]


@dataclass(frozen=True)
class Closure:
    """One line of a list, its dates checked."""

    row: Row
    closed: str
    reopened: str  # "" when the city gives no believable date
    printed: str  # what the reopening column says instead of a date
    bad_reopening: bool


def fetch(saver: Saver, since: date) -> None:
    """Save the page's list, and the PDF of each other year the dates reach into."""
    saver.pause_seconds = PAUSE_SECONDS
    session = Session(saver, saver.user_agent, Page)
    today = today_utc().date()
    page = session.ask(URL, check=_expect_list)
    shown, rows = _page_list(page)
    _save(saver, shown, URL, rows, since)
    for year in range(since.year, today.year + 1):
        if year == shown:
            continue
        address = _pdf_address(page, year, today)
        if address:
            forms.once(
                saver, f"{LISTS}-{year}-{today}.json", address, partial(_pdf_list, session, year, address, since)
            )
    _report(saver.folder, today)


def _save(saver: Saver, year: int, source: str, rows: list[Row], since: date) -> None:
    saved = [_saved(year, source, rows, since)]
    saver.keep(json.dumps(saved).encode(), f"{LISTS}-{year}-{today_utc().date()}.json", source)


def _saved(year: int, source: str, rows: list[Row], since: date) -> Row:
    return {"Year": year, "Source": source, "Since": since.isoformat(), "Asked": today_utc().date().isoformat()} | {
        "Rows": rows
    }


def _tables(page: Page) -> list[HtmlElement]:
    found: list[HtmlElement] = page.tree.xpath("//table[caption[contains(., 'Food Closures')]]")
    return found


def _expect_list(page: Page) -> None:
    if len(_tables(page)) != 1:
        msg = f"{page.url}: not the page with one list of closings"
        raise WrongPageError(msg)


def _page_list(page: Page) -> tuple[int, list[Row]]:
    """The year the table's caption names, and its lines."""
    [table] = _tables(page)
    year = CAPTION.search(words(table.findall("caption")[0]))
    lines = [[words(cell) for cell in row] for row in table.iter("tr")]
    if year is None or not lines or lines[0] != PAGE_HEADINGS:
        msg = f"{page.url}: the list's caption or headings have changed"
        raise SourceError(msg)
    return int(year[1]), [_page_row(cells) for cells in lines[1:]]


def _page_row(cells: list[str]) -> Row:
    if len(cells) != len(PAGE_HEADINGS):
        msg = f"{URL}: a line with {len(cells)} cells: {cells}"
        raise SourceError(msg)
    name, address, reason, closed, reopened = cells
    zipped = ZIP_AT_END.match(address)
    street, zip_code = (zipped[1], zipped[2]) if zipped else (address.rstrip(","), "")
    return {"Name": name, "Address": street, "Zip": zip_code, "Reason": reason, "Closed": closed, "Reopened": reopened}


def _pdf_address(page: Page, year: int, today: date) -> str:
    """The page's link to the year's list; "" for a year that has only begun and has none yet."""
    links = page.tree.xpath("//a[normalize-space()=$wanted]/@href", wanted=f"{year} Closures")
    if not links and year == today.year:
        return ""
    address = urljoin(page.url, links[0]) if links else ""
    if urlsplit(address).hostname != PDF_HOST:
        msg = f"{page.url}: no link we may follow to the {year} closings: {address!r}"
        raise SourceError(msg)
    return quote(address, safe=":/%")


def _pdf_list(session: Session, year: int, address: str, since: date) -> list[Row]:
    page = session.ask(address, check=_expect_pdf)
    return [_saved(year, address, _pdf_rows(page.body), since)]


def _expect_pdf(page: Page) -> None:
    if not page.body.startswith(b"%PDF"):
        msg = f"{page.url}: not a PDF"
        raise WrongPageError(msg)


def _pdf_rows(body: bytes) -> list[Row]:
    """The rows of the table the file declares, after checking that they hold every character it prints."""
    with pdfplumber.open(io.BytesIO(body)) as pdf:
        printed = _by_mark(pdf.pages)
        rows = [_cells(row) for element in pdf.structure_tree for row in _elements(element, "TR")]
    held = {key for row in rows for cell in row for key in cell}
    loose = [key for key, chars in printed.items() if key not in held and any(c["text"].strip() for c in chars)]
    if loose:
        msg = f"Baltimore's PDF: text outside the table on page(s) {sorted({page for page, _ in loose})}"
        raise SourceError(msg)
    table = [[_cell_text(printed, cell) for cell in row] for row in rows]
    if not table or table[0] != PDF_HEADINGS:
        msg = "Baltimore's PDF: the table's headings have changed"
        raise SourceError(msg)
    return [_pdf_row(cells) for cells in table[1:]]


Key = tuple[int, int | None]  # a page and the mark its characters carry


def _by_mark(pages: list[PdfPage]) -> dict[Key, list[Any]]:
    found: dict[Key, list[Any]] = defaultdict(list)
    for number, page in enumerate(pages, 1):
        for char in page.chars:
            found[number, char.get("mcid")].append(char)
    return found


def _elements(element: dict[str, Any], kind: str) -> Iterator[dict[str, Any]]:
    if element["type"] == kind:
        yield element
        return
    for child in element.get("children", []):
        yield from _elements(child, kind)


def _marks(element: dict[str, Any], page: int) -> Iterator[Key]:
    page = element.get("page_number", page)
    yield from ((page, mark) for mark in element.get("mcids", []))
    for child in element.get("children", []):
        yield from _marks(child, page)


def _cells(row: dict[str, Any]) -> list[list[Key]]:
    return [list(_marks(cell, row.get("page_number", 0))) for cell in row.get("children", [])]


def _cell_text(printed: dict[Key, list[Any]], cell: list[Key]) -> str:
    text = extract_text([char for key in cell for char in printed.get(key, [])])
    return " ".join(WRAPPED_HYPHEN.sub("-", text).split())


def _pdf_row(cells: list[str]) -> Row:
    if len(cells) != len(PDF_HEADINGS):
        msg = f"Baltimore's PDF: a line with {len(cells)} cells: {cells}"
        raise SourceError(msg)
    name, number, direction, street, zip_code, reason, closed, reopened = cells
    address = " ".join(filter(None, (number, direction, street)))
    return {"Name": name, "Address": address, "Zip": zip_code, "Reason": reason, "Closed": closed, "Reopened": reopened}


def _day(printed: str) -> str:
    """'1/2/2026' -> '2026-01-02'; "" for anything else, such as a year typed short or a day no month has."""
    typed = US_DATE.fullmatch(printed)
    if not typed:
        return ""
    month, dom, year = (int(part) for part in typed.groups())
    if not (date.min.year <= year and 1 <= month <= DECEMBER and 1 <= dom <= monthrange(year, month)[1]):
        return ""
    return date(year, month, dom).isoformat()


def _closure(row: Row, year: int, asked: str) -> Closure | None:
    """The line with its dates checked; None when its closing isn't dated within the list's year and the past."""
    closed = _day(row["Closed"])
    if not closed.startswith(f"{year}-") or closed > asked:
        return None
    reopened = _day(row["Reopened"])
    if not reopened:
        return Closure(row, closed, "", row["Reopened"], bad_reopening=False)
    if not closed <= reopened <= asked:
        return Closure(row, closed, "", "", bad_reopening=True)
    return Closure(row, closed, reopened, "", bad_reopening=False)


def _checked(saved: Row) -> tuple[list[Closure], int]:
    """A list's usable lines, and how many had no believable closing date."""
    found = [_closure(row, saved["Year"], saved["Asked"]) for row in saved["Rows"]]
    kept = [closure for closure in found if closure]
    return kept, len(found) - len(kept)


def _report(folder: Path, today: date) -> None:
    """Say what was left out, and stop when a list is mostly doubtful."""
    for saved in saved_rows(folder, LISTS):
        if saved["Asked"] != today.isoformat():
            continue
        kept, undated = _checked(saved)
        if not kept or undated > MOST_UNDATED:
            msg = f"{saved['Source']}: {undated} closings without a believable date, {len(kept)} with one"
            raise SourceError(msg)
        bad = sum(closure.bad_reopening for closure in kept)
        sys.stderr.write(
            f"baltimore-city {saved['Year']}: {undated} closing(s) left out for their date, "
            f"{bad} reopening date(s) left out as before the closing or in the future\n"
        )


def read(folder: Path) -> Iterator[Visit]:
    """One visit per closing, and one per day a place was approved to re-open."""
    ids: Counter[str] = Counter()
    reopened: set[str] = set()
    for saved in saved_rows(folder, LISTS):
        for closure in _checked(saved)[0]:
            yield from _visits(closure, saved, ids, reopened)


def _visits(closure: Closure, saved: Row, ids: Counter[str], reopened: set[str]) -> Iterator[Visit]:
    row = closure.row
    place = slugged(row["Name"], row["Address"], row["Zip"])
    visit = partial(
        Visit,
        place_id=place,
        name=row["Name"],
        address=row["Address"],
        city=CITY,
        zip=row["Zip"],
        link=saved["Source"],
    )
    if closure.closed >= saved["Since"]:
        visit_id = f"{place}/closed/{closure.closed}"
        ids[visit_id] += 1
        yield visit(
            id=visit_id if ids[visit_id] == 1 else f"{visit_id}/{ids[visit_id]}",
            date=closure.closed,
            order="1",
            kind="Closure",
            result=CLOSING,
            findings=_findings(closure),
        )
    again = f"{place}/reopened/{closure.reopened}"
    if closure.reopened >= saved["Since"] and again not in reopened:
        reopened.add(again)
        yield visit(id=again, date=closure.reopened, order="2", kind="Reopening", result=REOPENING)


def _findings(closure: Closure) -> tuple[Finding, ...]:
    """The reason, and any word the city prints where the reopening date goes."""
    reason = (Finding(closure.row["Reason"]),)
    return (*reason, Finding(REOPEN_COLUMN, note=closure.printed)) if closure.printed else reason


AGENCY = Agency(
    id="baltimore-city",
    name="Baltimore City Health Department",
    area="Baltimore City, Maryland: closures only",
    state="MD",
    page_url=URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "This lists only closings, so a place that isn't here hasn't been shown to be clean. The city gives no "
        "reopening date for some, which may since have reopened or gone out of business."
    ),
)
