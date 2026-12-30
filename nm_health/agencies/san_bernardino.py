# Copyright (c) 2026 nm_health contributors
"""San Bernardino County, California: the list of food places, each place's history, then each report PDF.

The list is newest first, so it is read until a page reaches past the window. A history covers one permit, so a place
with several food permits is asked for each. Violations are only in the PDF report (`san_bernardino_form.py`).
The PDFs name inspectors and whoever signed, so only the rows read from them are saved.
"""

import hashlib
import json
import re
import sys
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.error import HTTPError

import lxml.html
from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import (
    SERVER_ERROR,
    TRUST,
    Row,
    Saver,
    SourceError,
    patiently,
    saved_rows,
    text,
    us_day,
)
from nm_health.agencies.forms import WrongPageError, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.agencies.san_bernardino_form import BLANK_FORM, Expected, OtherProgramError, UnreadableError, read_report
from nm_health.archive import download, is_pdf
from nm_health.feed import today_utc
from nm_health.statuses import CLOSED, FAILING, FIXES_OWED, GOOD, NO_GRADE, Doors, Meaning, State, status_table

SITE = "https://ehscsp.dph.sbcounty.gov"
PAGE_URL = f"{SITE}/FacilityList/Food"
LIST_URL = f"{SITE}/FacilityList.aspx/getFacilityList"
SUMMARY_URL = f"{SITE}/Permit.aspx/getPermitSummary"
PERMIT_URL = f"{SITE}/Permit.aspx/getInspections"
REPORTS_URL = "https://uploads.dph.sbcounty.gov/reports"
PAUSE_SECONDS = 2.0
FOOD_PERMITS = "16"  # the list's filter for food places
PAGE_ROWS = 50
NOT_FOUND = 404
READER_VERSION = 3  # raise after mending the reader, so reports it set aside are asked for again
MOST_ASIDE_SHARE = 0.1  # more reports set aside than this means a form changed
ENOUGH_TO_JUDGE = 20
FULL_SCORE = 100
A_FROM, B_FROM, C_FROM = 90, 80, 70  # the county's grades
DIGEST_CHARS = 8
LIST, HISTORY, REPORTS, ASIDE = "list", "history", "report", "aside"
HISTORY_COLUMNS = ("InspectionDate", "SerialNumber", "Service", "Result", "Action", "Score", "Report", "RecordID")
# A place's permits that aren't about food safety.
NOT_FOOD = re.compile(r"\bpool\b|\bspa\b|spray ground|edible food|waterslide|bathing", re.IGNORECASE)
PLAN_CHECK = re.compile(r"\bPlan Check\b", re.IGNORECASE)  # a review of building plans, not an inspection
ATTEMPTED = "008 "  # the service code of a visit that found nobody to inspect
NOTHING_CITED = "0 violations"
CLOSED_BY = "13 Permit Suspended / Facility Closed"
STILL_CLOSED = "18 Permit Suspension Continuance"
REOPENED_BY = "15 Permit Reinstated / Facility Re-opened"
SUSPENDED = "Permit suspension"  # a report's own item for it, when the list's action doesn't say so
SUSPENSION_ITEM = re.compile(r"permit\W*suspension\b", re.IGNORECASE)
BELOW_C = "Closure"  # the county's guide's word for under 70; only the action says a place was closed
NO_RESULT = "No overall result given"
STATUSES = status_table(
    {
        "A": GOOD,
        "B": FIXES_OWED,
        "C": FAILING,
        BELOW_C: Meaning(State.FAILING, Doors.UNKNOWN),
        CLOSED_BY: CLOSED,
        STILL_CLOSED: CLOSED,
        SUSPENDED: CLOSED,
        REOPENED_BY: Meaning(State.NO_GRADE, Doors.OPEN),  # what closed it is fixed; not a pass
        NO_RESULT: NO_GRADE,
    }
)
DAY_ORDER = {CLOSED_BY: "1", STILL_CLOSED: "1", SUSPENDED: "1", REOPENED_BY: "2"}  # on one day, over any other visit
NOT_POSTED = "The county hasn't posted the report of this inspection yet"
BLANK = "The report the county posted for this inspection is blank"
NOT_READ = "The violations couldn't be read with certainty; see the county's report"


def fetch(saver: Saver, since: date) -> None:
    """Save each listed place's inspections since the date, then the rows of each one's report."""
    saver.pause_seconds = PAUSE_SECONDS
    today = today_utc().date()
    for place in _listed(saver, since, today):
        for row in filter(_has_violations_to_read, _history(saver, place, since)):
            _save_report(saver, row)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection; attempts are counted out, and reports set aside are named."""
    reports = {row["Serial"]: row for row in saved_rows(folder, REPORTS)}
    aside = list(saved_rows(folder, ASIDE))
    _expect_mostly_read(len(reports), len(aside))
    for row in aside:
        sys.stderr.write(f"san-bernardino: set aside {row['Serial']}: {row['SetAside']}\n")
    rows = list({row["Serial"]: row for row in saved_rows(folder, HISTORY)}.values())
    tried = [row for row in rows if not row["Service"].startswith(ATTEMPTED)]
    if len(tried) < len(rows):
        sys.stderr.write(f"san-bernardino: {len(rows) - len(tried)} attempted visit(s) left out\n")
    inspected = [row for row in tried if _is_food_inspection(row, reports.get(row["Serial"], {}))]
    if len(inspected) < len(tried):
        sys.stderr.write(f"san-bernardino: {len(tried) - len(inspected)} plan checks and bathing places left out\n")
    blank = {row["Serial"] for row in aside if row["SetAside"] == BLANK_FORM}
    for row in inspected:
        yield _visit(row, reports.get(row["Serial"]), is_blank=row["Serial"] in blank)


def _is_food_inspection(row: Row, report: Row) -> bool:
    return "Other" not in report and not PLAN_CHECK.search(row["Service"])


def _expect_mostly_read(read_count: int, aside_count: int) -> None:
    total = read_count + aside_count
    if total >= ENOUGH_TO_JUDGE and aside_count > total * MOST_ASIDE_SHARE:
        msg = f"san-bernardino: {aside_count} of {total} reports couldn't be read; has a form changed?"
        raise SourceError(msg)


def _ask(saver: Saver, url: str, question: Row) -> Row | str:
    """What the site's own script would get: the `d` of its JSON answer."""
    body = json.dumps(question).encode()
    answer = patiently(lambda: download(url, saver.user_agent, saver.timeout_seconds, TRUST, body))
    time.sleep(saver.pause_seconds)
    found: Row | str = json.loads(answer)["d"]
    return found


# ---------- The list of places ----------


def _listed(saver: Saver, since: date, today: date) -> Iterator[Row]:
    """Places inspected since the date, newest first; a place that moved while we paged is taken once."""
    taken: set[str] = set()
    for place in (row for page in _pages(saver, since, today) for row in page["Rows"]):
        if place["Date"] >= since.isoformat() and place["Place"] not in taken:
            taken.add(place["Place"])
            yield place


def _pages(saver: Saver, since: date, today: date) -> Iterator[Row]:
    """The list's pages, up to the first that reaches past the window."""
    number, more = 1, True
    while more:
        page = _saved_page(saver, number, today)
        yield page
        more = number * PAGE_ROWS < page["Total"] and page["Rows"][-1]["Date"] >= since.isoformat()
        number += 1


def _saved_page(saver: Saver, number: int, today: date) -> Row:
    name = f"{LIST}-{today}-{number:04d}.json"
    return forms.once(saver, name, LIST_URL, lambda: [_list_page(saver, number)])[0]


def _list_page(saver: Saver, number: int) -> Row:
    model = {"Page": number, "latitude": 0, "longitude": 0, "Score": ""}
    question = {"mdl": {**model, "Permit": FOOD_PERMITS, "Sort": "inspection desc"}, "searchFor": ""}
    html, shown, total, *_ = str(_ask(saver, LIST_URL, question)).split("|")
    if int(shown) != number:
        msg = f"asked for page {number} of the list and was shown {shown}"
        raise WrongPageError(msg)
    tree = lxml.html.fromstring(f"<div>{html}</div>")
    rows = [_listed_place(row) for row in tree.findall("./div[@class='row']")]
    expected = min(PAGE_ROWS, int(total) - (number - 1) * PAGE_ROWS)
    forms.expect_all(f"san-bernardino list page {number}", len(rows), expected)
    if [row["Date"] for row in rows] != sorted((row["Date"] for row in rows), reverse=True):
        msg = f"page {number} of the list isn't newest first"
        raise SourceError(msg)
    return {"Total": int(total), "Rows": rows}


def _labelled(row: HtmlElement, label: str) -> str:
    """What a listed row prints after the label."""
    for span in row.iter("span"):
        parent = span.getparent()
        if parent is not None and words(span).startswith(label):
            return words(parent).removeprefix(words(span)).strip()
    msg = f"a listed place without its {label!r}"
    raise SourceError(msg)


def _listed_place(row: HtmlElement) -> Row:
    found = re.search(r"ViewFacInfo\(\"(FA\d+)\"\)", row.get("onclick", ""))
    if found is None:
        msg = "a listed place without its number"
        raise SourceError(msg)
    day = us_day({"Date": _labelled(row, "Inspection:")}, "Date")
    return {"Place": found[1], "Date": day, "Scores": _labelled(row, "Score:")}


# ---------- One place's history ----------


def _history(saver: Saver, place: Row, since: date) -> list[Row]:
    """The place's inspections; asked again each day while a recent one has no report."""
    digest = hashlib.sha256(place["Scores"].encode()).hexdigest()[:DIGEST_CHARS]
    name = f"{HISTORY}-{place['Place']}-{place['Date']}-{digest}.json"
    return forms.once_shown(saver, name, SUMMARY_URL, lambda: _inspections(saver, place["Place"], since), _all_posted)


def _all_posted(rows: list[Row]) -> bool:
    return all(row["Posted"] for row in rows)


def _inspections(saver: Saver, place: str, since: date) -> list[Row]:
    summary = _summary(saver, place)
    permits = dict(zip(summary["AllPE"].split("|"), summary["AllPEDesc"].split("|"), strict=True))
    other = {permit for permit, kind in permits.items() if NOT_FOOD.search(kind)}
    found = _columns(summary)
    covered = {row["RecordID"] for row in found}
    for permit in permits.keys() - other - covered - {""}:
        found += _permit_inspections(saver, permit)
    where = {key: " ".join(summary[key].replace("\\'", "'").split()) for key in ("Address", "City", "Zip")}
    name = " ".join(summary["FacilityName"].replace("\\'", "'").split())
    kept = (row for row in found if row["RecordID"] not in other)
    rows = ({**_past(row), "Place": place, "Name": name, **where} for row in kept)
    return [row for row in rows if row["Date"] >= since.isoformat()]


def _summary(saver: Saver, place: str) -> Row:
    answer = _ask(saver, SUMMARY_URL, {"mdl": {"FacilityID": place, "RecordID": ""}})
    if not isinstance(answer, dict) or answer.get("FacilityID") != place:
        msg = f"asked for {place} and was shown another place"
        raise WrongPageError(msg)
    return answer


def _permit_inspections(saver: Saver, permit: str) -> list[Row]:
    answer = _ask(saver, PERMIT_URL, {"mdl": {"RecordID": permit}})
    if not isinstance(answer, dict):
        msg = f"no history of permit {permit}"
        raise SourceError(msg)
    found = _columns(answer)
    if any(row["RecordID"] != permit for row in found):
        msg = f"asked for permit {permit} and was shown another"
        raise WrongPageError(msg)
    return found


def _columns(answer: Row) -> list[Row]:
    """The history's side-by-side lists, as one row each."""
    columns = [answer[key].split("|") for key in HISTORY_COLUMNS]
    if len({len(column) for column in columns}) != 1:
        msg = f"the history's lists differ in length: {[len(column) for column in columns]}"
        raise SourceError(msg)
    rows = (dict(zip(HISTORY_COLUMNS, cells, strict=True)) for cells in zip(*columns, strict=True))
    return [row for row in rows if row["SerialNumber"]]


def _past(row: Row) -> Row:
    return {
        "Serial": row["SerialNumber"],
        "Date": us_day(row, "InspectionDate"),
        "Service": text(row, "Service"),
        "Action": text(row, "Action"),
        "Score": text(row, "Score"),
        "Posted": bool(row["Report"]),
    }


# ---------- The reports ----------


def _has_violations_to_read(row: Row) -> bool:
    return row["Posted"] and row["Score"] != NOTHING_CITED and not row["Service"].startswith(ATTEMPTED)


def _report_url(serial: str) -> str:
    return f"{REPORTS_URL}/{serial}.pdf"


def _save_report(saver: Saver, row: Row) -> None:
    """The report's rows, asked for unless saved already."""
    serial = row["Serial"]
    url = _report_url(serial)
    kept, set_aside = f"{REPORTS}-{serial}.json", f"{ASIDE}-{READER_VERSION}-{serial}.json"
    if any(saver.reuse(url, name) is not None for name in (kept, set_aside)):
        return
    body = _download(saver, url)
    if body is None:
        return
    expected = Expected(serial, date.fromisoformat(row["Date"]), row["Place"], row["Score"])
    try:
        saved: Row = {"Serial": serial, "Findings": read_report(body, expected)}
    except OtherProgramError as error:
        saved = {"Serial": serial, "Other": str(error)}
    except UnreadableError as error:
        kept, saved = set_aside, {"Serial": serial, "SetAside": str(error)}
    saver.keep(json.dumps([saved]).encode(), kept, url)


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


def _score(row: Row) -> float:
    """The inspection's score; 0 when it wasn't scored ("2 violations", or nothing)."""
    value = text(row, "Score")
    return float(value) if value.replace(".", "", 1).isdigit() else 0


def _result(row: Row, report: Row | None) -> str:
    """The action, or an item of the report, says a place closed; otherwise the score gives the county's grade."""
    action = text(row, "Action")
    if action in (CLOSED_BY, STILL_CLOSED, REOPENED_BY):
        return action
    if report is not None and any(SUSPENSION_ITEM.match(found["Text"]) for found in report["Findings"]):
        return SUSPENDED
    score = _score(row)
    if not score:
        return NO_RESULT
    grades = ((A_FROM, "A"), (B_FROM, "B"), (C_FROM, "C"))
    return next((grade for lowest, grade in grades if score >= lowest), BELOW_C)


def _missing(row: Row, *, is_blank: bool) -> tuple[Finding, ...]:
    """Why an inspection with something to cite shows no violations."""
    if is_blank:
        return (Finding(BLANK),)
    if row["Score"] == NOTHING_CITED or _score(row) == FULL_SCORE:
        return ()
    return (Finding(NOT_READ if row["Posted"] else NOT_POSTED),)


def _findings(row: Row, report: Row | None, *, is_blank: bool) -> tuple[Finding, ...]:
    if report is None:
        return _missing(row, is_blank=is_blank)
    return tuple(Finding(f["Text"], f["Code"], f["Note"], f["Serious"]) for f in report["Findings"])


def _visit(row: Row, report: Row | None, *, is_blank: bool = False) -> Visit:
    score, result = _score(row), _result(row, report)
    return Visit(
        id=row["Serial"],
        place_id=row["Place"],
        name=text(row, "Name"),
        address=text(row, "Address"),
        date=row["Date"],
        order=DAY_ORDER.get(result, ""),
        result=result,
        kind=" ".join(row["Service"].split()[1:]),
        city=text(row, "City"),
        zip=text(row, "Zip"),
        score=f"{score:g}" if score else "",
        link=_report_url(row["Serial"]) if row["Posted"] else f"{SITE}/Facility/{row['Place']}",
        findings=_findings(row, report, is_blank=is_blank),
    )


AGENCY = Agency(
    id="san-bernardino-county",
    name="San Bernardino County Environmental Health Services",
    area="San Bernardino County, California",
    state="CA",
    page_url=PAGE_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "A score under 70 is called Closure in the county's guide, but a place is shown closed only when the county "
        "recorded that it closed. A report that couldn't be read with certainty shows no violations, and says so."
    ),
)
