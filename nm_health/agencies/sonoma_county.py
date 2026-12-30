# Copyright (c) 2026 nm_health contributors
"""Sonoma County, California: the document search of Environmental Health, then each inspection report PDF.

The search has no date filter, so every document is listed by the first character of the place's name, and only
food inspections since the date are kept. Reports name permit holders and staff, so only the rows read are saved.
"""

import hashlib
import json
import re
import string
import sys
import time
from collections import Counter
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote

from nm_health.agencies import forms
from nm_health.agencies.collect import (
    SERVER_ERROR,
    TRUST,
    Row,
    Saver,
    SourceError,
    patiently,
    saved_rows,
    us_day,
)
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.agencies.sonoma_county_form import (
    GREEN,
    NO_RESULT,
    NOT_APPLICABLE,
    RED,
    YELLOW,
    UnreadableError,
    read_report,
)
from nm_health.archive import download, is_pdf
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, NO_GRADE, status_table

SITE = "https://onbaseprodext.sonoma-county.org/EHSEP5"
PAGE_URL = f"{SITE}/services/document-search/index.html"
SEARCH_URL = f"{SITE}/api/CustomQuery/KeywordSearch"
DOCUMENT_URL = f"{SITE}/api/Document/"
FOOD_QUERY, NAME_KEYWORD = 204, 163
INSPECTION = "Inspections - FOOD"
SCANNED = "Image"
PAUSE_SECONDS = 3.0
SEARCH_TIMEOUT_SECONDS = 240  # a common first letter lists tens of thousands of documents
NOT_FOUND = 404
# The county's firewall refuses a search for "¡", so a name that starts so isn't found.
STARTS = string.ascii_uppercase + string.digits + "\"'#$&(+-.@![{_~`"
LONGEST_START = 4  # a search still cut short at this many characters stops the fetch
HOME_KITCHEN = re.compile(r"cottage food|\bCFO\b|\bMEHKO\b|home kitchen|microenterprise", re.IGNORECASE)
PERMIT = re.compile(r"PR\d{7}")
DIGEST_CHARS = 8
READER_VERSION = 2  # raise after mending the reader, so reports it set aside are asked for again
MOST_ASIDE_SHARE = 0.25  # about a tenth of what is filed as an inspection is something else
ENOUGH_TO_JUDGE = 40
LIST, REPORTS, ASIDE = "list", "report", "aside"
NOT_READ = "The violations couldn't be read with certainty; see the county's report"
SCAN = "a scanned image"
STATUSES = status_table({GREEN: GOOD, YELLOW: FIXES_OWED, RED: CLOSED, NOT_APPLICABLE: NO_GRADE, NO_RESULT: NO_GRADE})
DAY_ORDER = {RED: "1"}  # a closure stands over another visit on its day


def fetch(saver: Saver, since: date) -> None:
    """List every document, then save the rows of each food inspection report since the date."""
    saver.pause_seconds = max(saver.pause_seconds, PAUSE_SECONDS)
    today = today_utc().date()
    listed = [row for start in STARTS for row in _listed(saver, start, since, today)]
    seen: Counter[str] = Counter()
    for row in sorted({row["Id"]: row for row in listed}.values(), key=_filed):
        seen[_filed(row)] += 1
        _save_report(saver, row, f"{_filed(row)}-{seen[_filed(row)]}")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per report whose date and result are certain; the rest are named."""
    reports = list(saved_rows(folder, REPORTS))
    aside = list(saved_rows(folder, ASIDE))
    for row in aside:
        sys.stderr.write(f"sonoma-county: set aside {row['Key']}: {row['SetAside']}\n")
    _expect_mostly_read(len(reports), sum(row["SetAside"] != SCAN for row in aside))
    for row in (*reports, *aside):
        if "Date" in row:
            yield _visit(row)


def _expect_mostly_read(read_count: int, aside_count: int) -> None:
    total = read_count + aside_count
    if total >= ENOUGH_TO_JUDGE and aside_count > total * MOST_ASIDE_SHARE:
        msg = f"sonoma-county: {aside_count} of {total} reports couldn't be read; has a form changed?"
        raise SourceError(msg)


# ---------- The list of documents ----------


def _listed(saver: Saver, start: str, since: date, today: date) -> list[Row]:
    """Food inspections of places whose name starts so, splitting a search the site cuts short."""
    name = f"{LIST}-{today}-{start.encode().hex()}.json"
    answer = forms.once(saver, name, SEARCH_URL, lambda: [_search(saver, start, since)])[0]
    if not answer["Truncated"]:
        return list(answer["Rows"])
    if len(start) == LONGEST_START:
        msg = f"sonoma-county: names starting {start!r} are still cut short"
        raise SourceError(msg)
    return [row for more in f"{STARTS} " for row in _listed(saver, start + more, since, today)]


def _search(saver: Saver, start: str, since: date) -> Row:
    keyword = {"ID": NAME_KEYWORD, "Value": f"{start}*", "KeywordOperator": "="}
    question = {"QueryID": FOOD_QUERY, "Keywords": [keyword], "FromDate": None, "ToDate": None, "QueryLimit": 0}
    body = json.dumps(question).encode()
    answer = patiently(lambda: _answer(saver, body))
    time.sleep(saver.pause_seconds)
    rows = [_listed_row(found) for found in answer["Data"]]
    kept = [row for row in rows if row and row["Filed"] >= since.isoformat()]
    return {"Truncated": answer["Truncated"], "Rows": kept}


def _answer(saver: Saver, question: bytes) -> Row:
    wait = max(saver.timeout_seconds, SEARCH_TIMEOUT_SECONDS)
    body = download(SEARCH_URL, saver.user_agent, wait, TRUST, question)
    if not body.lstrip().startswith(b'{"'):
        msg = f"{SEARCH_URL}: not the data asked for"
        raise WrongPageError(msg)
    found: Row = json.loads(body)
    if not isinstance(found.get("Truncated"), bool) or not isinstance(found.get("Data"), list):
        msg = f"{SEARCH_URL}: not a list of documents"
        raise WrongPageError(msg)
    return found


def _listed_row(found: Row) -> Row | None:
    """A food inspection's row; None for other documents, and for home kitchens."""
    values = [column["Value"] for column in found["DisplayColumnValues"]]
    name, address, kind, received, filed = (" ".join((value or "").split()) for value in values)
    permit = PERMIT.search(found["Name"])
    if kind != INSPECTION or permit is None or HOME_KITCHEN.search(name):
        return None
    days = {
        key: us_day({"d": value.partition(" ")[0]}, "d") for key, value in (("Received", received), ("Filed", filed))
    }
    return {"Id": found["ID"], "Permit": permit[0], "Name": name, "Address": address,
            "Scanned": found["DisplayType"] == SCANNED, **days}  # fmt: skip


def _filed(row: Row) -> str:
    """What names a document from one session to the next."""
    return f"{row['Permit']}-{row['Filed']}-{row['Received']}"


# ---------- The reports ----------


def _save_report(saver: Saver, row: Row, key: str) -> None:
    """The report's rows, asked for unless saved already."""
    url = f"{DOCUMENT_URL}{quote(row['Id'], safe='')}/"
    named = f"{key}-{hashlib.sha256(row['Name'].encode()).hexdigest()[:DIGEST_CHARS]}"
    kept, set_aside = f"{REPORTS}-{named}.json", f"{ASIDE}-{READER_VERSION}-{named}.json"
    if any(saver.reuse(url, name) is not None for name in (kept, set_aside)):
        return
    if row["Scanned"]:
        saver.keep(json.dumps([{"Key": key, "SetAside": SCAN}]).encode(), set_aside, url)
        return
    body = _download(saver, url)
    if body is None:
        return
    listed = {"Key": key, "Permit": row["Permit"], "Listed": {"Name": row["Name"], "Address": row["Address"]}}
    try:
        saved: Row = {**listed, **read_report(body, row["Permit"])}
    except UnreadableError as error:
        saved = {"Key": key, "SetAside": str(error)}
    saver.keep(json.dumps([saved]).encode(), set_aside if "SetAside" in saved else kept, url)


def _download(saver: Saver, url: str) -> bytes | None:
    """The PDF, or None when the site fails on this one address; the fetch reports those."""
    try:
        body = patiently(lambda: download(url, saver.user_agent, saver.timeout_seconds, TRUST))
    except HTTPError as error:
        if error.code != NOT_FOUND and error.code < SERVER_ERROR:
            raise
        body = b""
    time.sleep(saver.pause_seconds)
    if is_pdf(body):
        return body
    saver.skip(url)
    return None


# ---------- What is read ----------


def _findings(row: Row) -> tuple[Finding, ...]:
    if "Findings" not in row:
        return (Finding(NOT_READ),)
    return tuple(Finding(f["Text"], f["Code"], f["Note"], f["Serious"]) for f in row["Findings"])


def _visit(row: Row) -> Visit:
    return Visit(
        id=row["Key"],
        place_id=row["Permit"],
        name=row["Name"] or row["Listed"]["Name"],
        address=row["Address"] or row["Listed"]["Address"],
        date=row["Date"],
        order=DAY_ORDER.get(row["Result"], ""),
        result=row["Result"],
        city=row["City"],
        zip=row["Zip"],
        link=PAGE_URL,
        findings=_findings(row),
    )


AGENCY = Agency(
    id="sonoma-county",
    name="Sonoma County Environmental Health",
    area="Sonoma County, California",
    state="CA",
    page_url=PAGE_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "The result is the placard ticked on the report. Mobile food reports have no placard, so they show no "
        "result, and a mobile unit's closure would not show. Scanned reports are left out."
    ),
)
