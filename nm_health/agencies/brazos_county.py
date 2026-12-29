# Copyright (c) 2026 nm_health contributors
"""Brazos County (Bryan and College Station), Texas: two lists of places, each place's history, each report PDF.

Only retail (RF) and mobile (MF) food permits are asked for. The history and the PDFs name inspectors and
whoever signed, so only the rows read from them are saved.
"""

import json
import sys
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from urllib.error import HTTPError

from nm_health.agencies import forms
from nm_health.agencies.brazos_county_form import PRIORITY_POINTS, UNSCORED, Expected, UnreadableError, read_report
from nm_health.agencies.collect import SERVER_ERROR, Row, Saver, SourceError, saved_rows, text
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.archive import is_pdf
from nm_health.feed import today_utc
from nm_health.statuses import NO_GRADE, status_table

SITE = "https://brazos.inspect2go33.com"
PAGE_URL = f"{SITE}/Establishments"
LIST_URL = f"{SITE}/SearchEstablishments"
HISTORY_URL = f"{SITE}/GetAllInspections?id="
REPORT_URL = f"{SITE}/DownloadInspectionCheckListPdf?id="
FOOD_TYPES = ("RF", "MF")  # retail food and mobile food
PAUSE_SECONDS = 3.0
NOT_FOUND = 404
# Permit checklists on other forms, with pass or fail and no score: not food inspections.
PERMIT_CHECKS = ("Opening Inspection", "Walk Through")
READER_VERSION = 2  # raise after mending the reader, so reports it set aside are asked for again
MOST_ASIDE_SHARE = 0.1  # more reports set aside than this means the form changed
ENOUGH_TO_JUDGE = 20
PLACES, HISTORY, REPORTS, ASIDE = "places", "history", "report", "aside"
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})
NOT_READ = "The violations couldn't be read with certainty; see the county's report"
FOLLOW_UP = "The report is marked for a follow-up"
UNEXPLAINED = 'The report prints "PS" where the score goes, and doesn\'t say what it means'


def fetch(saver: Saver, since: date) -> None:
    """Save each food place's inspections since the date, then the rows of each one's report."""
    saver.pause_seconds = PAUSE_SECONDS
    session = forms.Session(saver, saver.user_agent, Page)
    for row in _inspections(session, since, today_utc().date()):
        _save_report(session, row)


def _inspections(session: forms.Session[Page], since: date, today: date) -> Iterator[Row]:
    """Every listed place's inspections, one place's history at a time."""
    for kind in FOOD_TYPES:
        for place in _places(session, kind, today):
            yield from _history(session, place, since, today)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection; permit checks are counted out, and reports set aside are named."""
    reports = {row["Id"]: row for row in saved_rows(folder, REPORTS)}
    aside = list(saved_rows(folder, ASIDE))
    _expect_mostly_read(len(reports), len(aside))
    for row in aside:
        sys.stderr.write(f"brazos-county: set aside {row['Id']}: {row['SetAside']}\n")
    rows = list({row["Id"]: row for row in saved_rows(folder, HISTORY)}.values())
    inspected = [row for row in rows if row["Purpose"] not in PERMIT_CHECKS]
    if len(inspected) < len(rows):
        sys.stderr.write(f"brazos-county: {len(rows) - len(inspected)} permit check(s) left out\n")
    for row in inspected:
        yield _visit(row, reports.get(row["Id"]))


def _expect_mostly_read(read_count: int, aside_count: int) -> None:
    total = read_count + aside_count
    if total >= ENOUGH_TO_JUDGE and aside_count > total * MOST_ASIDE_SHARE:
        msg = f"brazos-county: {aside_count} of {total} reports couldn't be read; has the form changed?"
        raise SourceError(msg)


def _data(page: Page) -> list[Row]:
    """The rows of the site's JSON answer."""
    if not page.body.lstrip().startswith(b"{"):
        msg = f"{page.url}: not the data asked for"
        raise WrongPageError(msg)
    found: list[Row] = json.loads(page.body)["data"]
    return found


def _expect_data(page: Page) -> None:
    """Ask again for anything that isn't the site's data."""
    _data(page)


def _places(session: forms.Session[Page], kind: str, today: date) -> list[Row]:
    name = f"{PLACES}-{kind}-{today}.json"
    return forms.once(session.saver, name, LIST_URL, lambda: _ask_places(session, kind))


def _ask_places(session: forms.Session[Page], kind: str) -> list[Row]:
    """Every permit of the type that has a number; rows without one are applications and test entries."""
    form = {"estName": "", "permitNo": "", "estAddress": "", "estType": kind}
    found = _data(session.ask(LIST_URL, form, _expect_data))
    if not found or any(row["applicationCode"] != kind for row in found):
        msg = f"asked for the {kind} places and was not shown them"
        raise SourceError(msg)
    return [
        {"Permit": row["permitNumber"], "Name": text(row, "name"), "Address": text(row, "address"),
         "Key": row["encryptedId"]}
        for row in found
        if row["permitNumber"]
    ]  # fmt: skip


def _history(session: forms.Session[Page], place: Row, since: date, today: date) -> list[Row]:
    """The place's inspections since the date, without the inspectors' names."""
    name = f"{HISTORY}-{place['Permit']}-{today}.json"
    url = HISTORY_URL + place["Key"]
    return forms.once(session.saver, name, url, lambda: _ask_history(session, place, url, since))


def _ask_history(session: forms.Session[Page], place: Row, url: str, since: date) -> list[Row]:
    found = _data(session.ask(url, check=_expect_data))
    about = {key: place[key] for key in ("Permit", "Name", "Address")}
    rows = [
        {**about, "Id": str(row["id"]), "Date": row["inspectionDate"][: len("2026-12-17")],
         "Purpose": text(row, "purpose"), "Key": row["encryptedId"]}
        for row in found
    ]  # fmt: skip
    return [row for row in rows if row["Date"] >= since.isoformat()]


def _save_report(session: forms.Session[Page], row: Row) -> None:
    """The report's rows, asked for unless saved already."""
    if row["Purpose"] in PERMIT_CHECKS:
        return
    saver, url = session.saver, REPORT_URL + row["Key"]
    kept, set_aside = f"{REPORTS}-{row['Id']}.json", f"{ASIDE}-{READER_VERSION}-{row['Id']}.json"
    if any(saver.reuse(url, name) is not None for name in (kept, set_aside)):
        return
    body = _download(session, url)
    if body is None:
        return
    expected = Expected(row["Permit"], date.fromisoformat(row["Date"]))
    try:
        saved: Row = {"Id": row["Id"], **read_report(body, expected)}
    except UnreadableError as error:
        kept, saved = set_aside, {"Id": row["Id"], "SetAside": str(error)}
    saver.keep(json.dumps([saved]).encode(), kept, url)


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
    session.saver.skip(url)
    return None


def _findings(report: Row | None) -> tuple[Finding, ...]:
    """What the report marks, then what else it says; or that it couldn't be read."""
    if report is None:
        return (Finding(NOT_READ),)
    found = [Finding(f["Text"], f["Code"], f["Note"], f["Points"] == PRIORITY_POINTS) for f in report["Findings"]]
    said = [UNEXPLAINED] if report["Score"] == "PS" else []
    said += [FOLLOW_UP] if report["FollowUp"] else []
    return (*found, *map(Finding, said))


def _visit(row: Row, report: Row | None) -> Visit:
    read_of = report or {}
    score = read_of.get("Score", "")
    return Visit(
        id=row["Id"],
        place_id=row["Permit"],
        name=text(row, "Name"),
        address=read_of.get("Address") or text(row, "Address"),
        date=row["Date"],
        result=NO_RESULT,
        kind=text(row, "Purpose"),
        city=read_of.get("City", ""),
        zip=read_of.get("Zip", ""),
        score="" if score in UNSCORED else score,
        link=REPORT_URL + row["Key"],
        findings=_findings(report),
    )


AGENCY = Agency(
    id="brazos-county",
    name="Brazos County Health District",
    area="Brazos County (Bryan and College Station), Texas",
    state="TX",
    page_url=PAGE_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "The county gives a score and no grade or pass/fail word, so none is shown, and a closure or permit "
        "suspension would not show. Some reports print PS or NS in place of a score."
    ),
)
