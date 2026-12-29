# Copyright (c) 2026 nm_health contributors
"""Fresno County, California: one search for the places, each place's documents, then each food report PDF.

The search gives every place with inspection reports since a date in one reply. The list of a place's documents
covers all its programs; food inspections are the ones titled "FOOD ...". Paper forms, mostly handwritten, are scanned
in under any title or none and dated the day they were added, so they aren't read. A document's address changes each time the
list is shown, so reports are saved under the document's number. The PDFs name people, so only the rows read from
them are saved (`fresno_county_form.py`).
"""

import json
import re
import sys
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import date
from pathlib import Path
from urllib.error import HTTPError

from nm_health.agencies import forms
from nm_health.agencies.collect import MOST_FAILED, SERVER_ERROR, Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.fresno_county_form import UnreadableError, read_report
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.archive import is_pdf
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, NO_GRADE, status_table

SITE = "https://www.fresnohealthinspections.org"
HOME_URL = f"{SITE}/"
SEARCH_URL = f"{SITE}/search-results/inspection"
PLACE_URL = f"{SITE}/search-results/inspection/facility"
REPORTS_KIND = "Inspection Reports"
FOOD_TITLE = "FOOD "  # how the title of a food inspection starts; hazardous materials are "CUPA ..."
HOME_KITCHENS = "FOOD Cottage "  # private people's homes
PROGRAMS = ("BODY ", "CUPA ", "EH ", "INST ", "LWST ", "Milk ", "REC ", "SWFP ", "WSYS ")  # not food service
PAUSE_SECONDS = 2.0
NOT_FOUND = 404
READER_VERSION = 1  # raise after mending the reader, so reports it set aside are asked for again
MOST_ASIDE_SHARE = 0.1  # more reports set aside than this means the form changed
ENOUGH_TO_JUDGE = 20
SEARCH, LISTED, DOCUMENTS, REPORTS, ASIDE = "search", "listed", "documents", "report", "aside"
STAMPED = "Facility closed"
NO_RESULT = "No overall result given"
STATUSES = status_table({STAMPED: CLOSED, NO_RESULT: NO_GRADE})
NOT_READ = "The violations couldn't be read with certainty; see the county's report"
PLACE_KEYS = ("ID", "Name", "Address", "City", "ZipCode")


def fetch(saver: Saver, since: date) -> None:
    """Save each place's food inspections since the date, then the rows of each one's report."""
    saver.pause_seconds = PAUSE_SECONDS
    session = forms.Session(saver, saver.user_agent, forms.Page)
    # From the year's first day a place's count only grows, so it names a list that is still whole.
    anchor = date(since.year, 1, 1)
    for place in _places(session, anchor):
        _save_place(session, place, anchor, since)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per food inspection; reports set aside are named."""
    reports = {row["Document"]: row for row in saved_rows(folder, REPORTS)}
    aside = list(saved_rows(folder, ASIDE))
    _expect_mostly_read(len(reports), len(aside))
    for row in aside:
        sys.stderr.write(f"fresno-county: set aside {row['Document']}: {row['SetAside']}\n")
    documents = {row["Document"]: row for row in saved_rows(folder, DOCUMENTS)}
    food = [row for row in documents.values() if _is_food(row)]
    _say_left_out(documents.values())
    for row in food:
        yield _visit(row, reports.get(row["Document"]))


def _is_food(row: Row) -> bool:
    title = row["Title"]
    return bool(title.startswith(FOOD_TITLE) and not title.startswith(HOME_KITCHENS))


def _say_left_out(documents: Iterable[Row]) -> None:
    left_out = Counter(_why_left_out(row["Title"]) for row in documents if not _is_food(row))
    for why, count in left_out.items():
        sys.stderr.write(f"fresno-county: left out {count:,} report(s): {why}\n")


def _why_left_out(title: str) -> str:
    if title.startswith(HOME_KITCHENS):
        return "home kitchens"
    return "other programs" if title.startswith(PROGRAMS) else "no standard title, mostly handwritten"


def _expect_mostly_read(read_count: int, aside_count: int) -> None:
    total = read_count + aside_count
    if total >= ENOUGH_TO_JUDGE and aside_count > total * MOST_ASIDE_SHARE:
        msg = f"fresno-county: {aside_count} of {total} reports couldn't be read; has the form changed?"
        raise SourceError(msg)


def _data(page: forms.Page) -> list[Row]:
    """The rows the page's table is filled from, as many as the page says there are."""
    printed = page.body.decode()
    start = printed.find('"Data":')
    if start < 0:
        msg = f"{page.url}: a page without its data"
        raise SourceError(msg)
    rows, end = json.JSONDecoder().raw_decode(printed, start + len('"Data":'))
    total = re.match(r',\s*"Total":(\d+)', printed[end:])
    if total is None:
        msg = f"{page.url}: a table without its total"
        raise SourceError(msg)
    forms.expect_all(page.url, len(rows), int(total[1]))
    return list(rows)


# ---------- The search ----------


def _places(session: forms.Session[forms.Page], anchor: date) -> list[Row]:
    """Every place with inspection reports since the date; the search stays set for the pages that follow."""
    token = session.ask(HOME_URL).tree.xpath("string(//input[@name='__RequestVerificationToken']/@value)")
    if not token:
        msg = "the home page gives no token for searching"
        raise SourceError(msg)
    start = f"{anchor.month}/{anchor.day}/{anchor.year}"
    blank = dict.fromkeys(("searchName", "searchAddress", "searchCity", "searchZip", "searchAPN"), "")
    form = {"__RequestVerificationToken": str(token), **blank, "searchDocType": REPORTS_KIND, "searchStartDate": start}
    found = _data(session.ask(SEARCH_URL, form))
    rows = [{**{key: text(row, key) for key in PLACE_KEYS}, "Count": row["NumberOfDocuments"]} for row in found]
    session.saver.keep(json.dumps(rows).encode(), f"{SEARCH}-{today_utc().date()}.json", SEARCH_URL)
    return rows


# ---------- One place's documents ----------


def _save_place(session: forms.Session[forms.Page], place: Row, anchor: date, since: date) -> None:
    """The place's documents, asked again only when it has more, or a report is still to be fetched."""
    url = f"{PLACE_URL}?id={place['ID']}"
    name = f"{LISTED}-{place['ID']}-{anchor.year}-{place['Count']}.json"
    addresses: dict[str, str] = {}
    listed = forms.once(session.saver, name, url, lambda: _documents(session, place, anchor, addresses))
    documents = [row for row in listed if row["Date"] >= since.isoformat()]
    session.saver.keep(json.dumps(documents).encode(), f"{DOCUMENTS}-{place['ID']}.json", url)
    wanted = [row for row in documents if _wanted(session.saver, row)]
    if wanted and not addresses:
        _documents(session, place, anchor, addresses)
    for row in wanted:
        if row["Document"] in addresses:
            _save_report(session, row, addresses[row["Document"]])


def _documents(session: forms.Session[forms.Page], place: Row, anchor: date, addresses: dict[str, str]) -> list[Row]:
    """The place's inspection reports; their addresses, good for this visit only, go into `addresses`."""
    page = session.ask(f"{PLACE_URL}?id={place['ID']}")
    found = _data(page)
    if any(row["FacilityID"] != place["ID"] for row in found):
        msg = f"asked for {place['ID']} and was shown another place"
        raise WrongPageError(msg)
    listed = [row for row in found if row["Type"] == REPORTS_KIND and row["Date"][:10] >= anchor.isoformat()]
    if len(listed) < place["Count"]:
        msg = f"{place['ID']}: {len(listed)} reports shown, {place['Count']} listed by the search"
        raise SourceError(msg)
    addresses.update({str(row["ID"]): SITE + row["URL"] for row in listed})
    where = {"Place": place["ID"], "Name": place["Name"], "Address": place["Address"]}
    where |= {"City": place["City"], "Zip": place["ZipCode"]}
    return [
        {"Document": str(row["ID"]), "Date": row["Date"][:10], "Title": " ".join(row["DocumentTitle"].split()), **where}
        for row in listed
    ]


# ---------- The reports ----------


def _names(document: str) -> tuple[str, str]:
    """The names a report's rows are saved under, read or set aside."""
    return f"{REPORTS}-{document}.json", f"{ASIDE}-{READER_VERSION}-{document}.json"


def _wanted(saver: Saver, row: Row) -> bool:
    """Whether a report is to be asked for: a food inspection that isn't saved."""
    if not _is_food(row):
        return False
    return all(saver.reuse(PLACE_URL, name) is None for name in _names(row["Document"]))


def _save_report(session: forms.Session[forms.Page], row: Row, url: str) -> None:
    body = _download(session, url)
    if body is None:
        return
    kept, set_aside = _names(row["Document"])
    saved: Row = {"Document": row["Document"]}
    try:
        saved |= read_report(body, row["Place"], date.fromisoformat(row["Date"]))
    except UnreadableError as error:
        kept, saved["SetAside"] = set_aside, str(error)
    session.saver.keep(json.dumps([saved]).encode(), kept, f"{PLACE_URL}?id={row['Place']}")


def _download(session: forms.Session[forms.Page], url: str) -> bytes | None:
    """The PDF, or None when the site fails on this one; the fetch reports those."""
    try:
        body = session.ask(url).body
    except HTTPError as error:
        if error.code != NOT_FOUND and error.code < SERVER_ERROR:
            raise
        body = b""
    if is_pdf(body):
        return body
    if len(session.saver.failed) == MOST_FAILED:
        msg = f"more than {MOST_FAILED} reports the site won't give"
        raise SourceError(msg)
    session.saver.failed.append(url)
    return None


# ---------- What is read ----------


def _visit(row: Row, report: Row | None) -> Visit:
    findings: tuple[Finding, ...]
    if report is None:
        result, findings = NO_RESULT, (Finding(NOT_READ),)
    else:
        result = STAMPED if report["Closed"] else NO_RESULT
        findings = tuple(Finding(f["Text"], f["Code"], f["Note"]) for f in report["Findings"])
    return Visit(
        id=row["Document"],
        place_id=row["Place"],
        name=text(row, "Name"),
        address=text(row, "Address"),
        date=row["Date"] if report is None else report["Date"],
        order=str(int(result == STAMPED)),  # a stamped report outranks others of its day
        result=result,
        kind=row["Title"].removeprefix(FOOD_TITLE),
        city=text(row, "City"),
        zip=text(row, "Zip"),
        link=f"{PLACE_URL}?id={row['Place']}",
        findings=findings,
    )


AGENCY = Agency(
    id="fresno-county",
    name="Fresno County Department of Public Health, Environmental Health Division",
    area="Fresno County, California",
    state="CA",
    page_url=HOME_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "The county gives no score or grade. A place is shown closed only when a report is stamped Facility Closed; "
        "a later report without the stamp doesn't by itself say the place has reopened. Handwritten reports, more than "
        "one in ten, can't be read here; some are about complaints, closings or reopenings."
    ),
)
