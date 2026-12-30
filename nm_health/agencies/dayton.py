# Copyright (c) 2026 nm_health contributors
"""Montgomery County (Dayton), Ohio: each day's search, then each listed inspection's report PDF.

A day's search lists each place once, with that day's report, so every day is searched by itself. A second
report of one place on the same day isn't listed. The PDF's name alone gives its address. The PDFs name
license holders and inspectors, so only the rows read from them are saved.
"""

import json
import re
import sys
import time
import urllib.request
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from http.client import HTTPMessage
from pathlib import Path
from typing import IO
from urllib.error import HTTPError

from nm_health.agencies import forms
from nm_health.agencies.collect import MOST_FAILED, SERVER_ERROR, Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.forms import Page, WrongPageError, words
from nm_health.agencies.ohio_form import UnreadableError, read_report
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.archive import is_pdf
from nm_health.feed import today_utc
from nm_health.statuses import NO_GRADE, status_table

SITE = "https://inspections.phdmc.org"
FORM_URL = f"{SITE}/find/router/restaurant"  # also starts the session a search needs
SEARCH_URL = f"{SITE}/find/process/restaurant"
RESULTS_URL = f"{SITE}/find/do_find"
REPORTS_URL = f"{SITE}/data/ir_pdfs"
PAUSE_SECONDS = 10.0  # the site's robots.txt asks for this between requests
PAGE_ROWS = 15
SETTLE_DAYS = 30  # a day older than this gets no more reports, so its list is asked for once
READER_VERSION = 3  # raise after mending the reader, so reports it set aside are asked for again
UNMARKED = "The report marks no item of its checklist, so it doesn't say what was checked"
MOST_ASIDE_SHARE = 0.25  # more reports set aside than this means the form changed
ENOUGH_TO_JUDGE = 20
DAYS, REPORTS, ASIDE = "day", "report", "aside"
PDF_NAME = re.compile(r"fd(\d+)(\d{5})(\d{8})\.pdf")  # place, inspection, date
NOT_FOUND = 404
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})
SAID_TITLE = "What the inspector wrote about closing or suspension"
TOTAL = "//span[@class='top-message'][starts-with(normalize-space(), 'Results:')]"
LISTED = "//dl/dt/a[@id]"


class PausingRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is one more request, so it waits like any other."""

    handler_order = urllib.request.HTTPRedirectHandler.handler_order - 1  # before the usual one

    def http_error_303(
        self, req: urllib.request.Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage
    ) -> object:
        """Wait, then follow."""
        time.sleep(PAUSE_SECONDS)
        return super().http_error_303(req, fp, code, msg, headers)


def _visitor(saver: Saver) -> forms.Session[Page]:
    session = forms.Session(saver, saver.user_agent, Page)
    session.opener.add_handler(PausingRedirect())
    return session


def fetch(saver: Saver, since: date) -> None:
    """Save each day's list, then the rows of each report it names."""
    saver.pause_seconds = PAUSE_SECONDS
    reports = _visitor(saver)
    today = today_utc().date()
    for passed in range((today - since).days + 1):
        for listed in _saved_day(saver, since + timedelta(days=passed), today):
            _save_report(reports, listed["Pdf"])


def read(folder: Path) -> Iterator[Visit]:
    """One visit per report that was read; attempts and reports set aside are counted aloud."""
    saved = list(saved_rows(folder, REPORTS))
    aside = list(saved_rows(folder, ASIDE))
    _expect_mostly_read(len(saved), len(aside))
    for row in aside:
        sys.stderr.write(f"dayton: set aside {row['Pdf']}: {row['SetAside']}\n")
    inspected = [row for row in saved if not row.get("Attempt")]
    if len(inspected) < len(saved):
        sys.stderr.write(f"dayton: {len(saved) - len(inspected)} attempt(s) with nothing inspected left out\n")
    for row in inspected:
        yield _visit(row)


def _expect_mostly_read(read_count: int, aside_count: int) -> None:
    total = read_count + aside_count
    if total >= ENOUGH_TO_JUDGE and aside_count > total * MOST_ASIDE_SHARE:
        msg = f"dayton: {aside_count} of {total} reports couldn't be read; has the form changed?"
        raise SourceError(msg)


def _saved_day(saver: Saver, day: date, today: date) -> list[Row]:
    settled = (today - day).days > SETTLE_DAYS
    name = f"{DAYS}-{day}.json" if settled else f"{DAYS}-{day}-asked-{today}.json"
    return forms.once(saver, name, SEARCH_URL, lambda: _day(saver, day))


def _day(saver: Saver, day: date) -> list[Row]:
    """Every place the day's search lists. Pages belong to a visitor's first search, so each day is a new one."""
    session = _visitor(saver)
    session.ask(FORM_URL)
    form = {"name": "", "address": "", "city": "", "from": day.isoformat(), "to": day.isoformat()}
    first = session.ask(SEARCH_URL, {**form, "search_type": "restaurant"}, lambda page: _expect_day(page, day))
    total = _total(first)
    listed = _listed(first)
    for offset in range(PAGE_ROWS, total, PAGE_ROWS):
        listed += _listed(session.ask(f"{RESULTS_URL}/{offset}", check=lambda page: _expect_day(page, day)))
    forms.expect_all(f"dayton {day}", len({row["Pdf"] for row in listed}), total)
    return listed


def _total(page: Page) -> int:
    found = page.tree.xpath(TOTAL)
    if not found:
        msg = f"{page.url}: no count of results"
        raise SourceError(msg)
    return int(words(found[0]).removeprefix("Results:"))


def _listed(page: Page) -> list[Row]:
    return [{"Pdf": link.get("id")} for link in page.tree.xpath(LISTED)]


def _expect_day(page: Page, day: date) -> None:
    """Every row says which search it answers."""
    for link in page.tree.xpath(LISTED):
        asked = {words(span) for span in link.xpath("span[starts-with(@class, 'start') or starts-with(@class, 'end')]")}
        if asked != {day.isoformat()}:
            msg = f"{page.url}: rows of another search than {day}"
            raise WrongPageError(msg)


def _url(pdf: str, pdf_date: date) -> str:
    return f"{REPORTS_URL}/{pdf_date:%Y/%m}/{pdf}"


def _parts(pdf: str) -> tuple[str, str, date] | None:
    """The place, inspection and date a report's name holds."""
    found = PDF_NAME.fullmatch(pdf)
    if not found:
        return None
    place, inspection, day = found.groups()
    return place, inspection, datetime.strptime(day, "%Y%m%d").date()  # noqa: DTZ007 - a calendar day


def _save_report(session: forms.Session[Page], pdf: str) -> None:
    """The report's rows, asked for unless saved already."""
    saver = session.saver
    stem = pdf.removesuffix(".pdf")
    kept, set_aside = f"{REPORTS}-{stem}.json", f"{ASIDE}-{READER_VERSION}-{stem}.json"
    parts = _parts(pdf)
    if parts is None:
        _keep(saver, set_aside, pdf, {"SetAside": "its name isn't fd, place, inspection and date"}, SEARCH_URL)
        return
    place, inspection, day = parts
    url = _url(pdf, day)
    if any(saver.reuse(url, name) is not None for name in (kept, set_aside)):
        return
    body = _download(session, url)
    if body is None:
        return
    try:
        row = read_report(body, day, (inspection, place))
    except UnreadableError as error:
        _keep(saver, set_aside, pdf, {"SetAside": str(error)}, url)
        return
    _keep(saver, kept, pdf, row, url)


def _keep(saver: Saver, name: str, pdf: str, row: Row, source: str) -> None:
    saver.keep(json.dumps([{"Pdf": pdf, **row}]).encode(), name, source)


def _download(session: forms.Session[Page], url: str) -> bytes | None:
    """The PDF, or None when the site fails on this one address; the fetch reports those."""
    try:
        body = session.ask(url).body
    except HTTPError as error:
        if error.code != NOT_FOUND and error.code < SERVER_ERROR:
            raise
        body = b""
    if is_pdf(body):
        return body
    if len(session.saver.failed) == MOST_FAILED:
        msg = f"{url}: more than {MOST_FAILED} reports the site won't give"
        raise SourceError(msg)
    session.saver.failed.append(url)
    return None


def _finding(found: Row) -> Finding:
    return Finding(found["Text"], found["Code"], found["Note"], found["Serious"])


def _visit(row: Row) -> Visit:
    pdf = text(row, "Pdf")
    parts = _parts(pdf)
    if parts is None:
        msg = f"dayton: no report is named {pdf!r}"
        raise SourceError(msg)
    place, _, day = parts
    said = [Finding(SAID_TITLE, note=sentence) for sentence in row["Said"]]
    if row.get("Unmarked"):
        said.append(Finding(UNMARKED))
    return Visit(
        id=pdf.removesuffix(".pdf"),
        place_id=place,
        name=text(row, "Name"),
        address=text(row, "Address"),
        date=day.isoformat(),
        result=NO_RESULT,
        kind=text(row, "Kind"),
        city=text(row, "City"),
        zip=text(row, "Zip"),
        link=_url(pdf, day),
        findings=(*map(_finding, row["Findings"]), *said),
    )


AGENCY = Agency(
    id="dayton",
    name="Public Health - Dayton & Montgomery County",
    area="Montgomery County (Dayton), Ohio",
    state="OH",
    page_url=FORM_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "Public Health gives no grade or pass/fail word, so none is shown. A report that couldn't be read with "
        "certainty is left out, as may be a place's second report on one day. What a review of critical control points, "
        "processes or variances found is told only in the report itself."
    ),
)
