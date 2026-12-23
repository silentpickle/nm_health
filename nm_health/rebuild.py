# Copyright (c) 2026 nm_health contributors
"""Rebuild inspections from archived PDFs.

Why: docs/DESIGN.md#preserve-sources-before-interpreting-them
"""

import json
import logging
import re
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

from nm_health.feed import FeedRecord, load_records
from nm_health.identity import normalized_address, split_dba
from nm_health.ingest.parser import InspectionReportParser
from nm_health.ingest.pdf_pages import UnreadablePdfError, misnumbered_page, missing_pages, page_texts
from nm_health.ingest.summary import SummaryLayoutError
from nm_health.legacy_parser import is_legacy, parse_legacy
from nm_health.model import Inspection, SetAside, Violation
from nm_health.settings import Settings
from nm_health.statuses import ALBUQUERQUE, unlisted
from nm_health.tags import tagged

LOG = logging.getLogger(__name__)
PAGE_BREAK = "\f"
PERMIT_LINE = re.compile(r"\(Permit\s*#\s*-\s*(?P<permit>[A-Za-z0-9-]+)\)\s*-\s*Operational\s*Status", re.IGNORECASE)
CURRENT_MARKER = "Inspection Result:"
LAYOUT_CURRENT = "current"
LAYOUT_LEGACY = "legacy"
LAYOUT_UNREADABLE = "unreadable"
NO_KNOWN_LAYOUT = "no known report layout"
# A dated weekly report in the current layout whose summary table gave no rows: untagged, or a new table layout.
FILE_MISSING = "the archived file is missing"
EMPTY_SUMMARY = "the summary table gave no inspection rows (is the PDF untagged, or is the table laid out anew?)"


@dataclass(frozen=True)
class Report:
    """One archived PDF and what came out of it."""

    file: str
    sha256: str
    week_start: str | None
    week_end: str | None
    source: str
    seen_at: str
    layout: str
    inspections: int
    amended_on: str | None = None  # the date the header says it was amended, as printed
    letterhead: bool = False  # page 1 carries the Environmental Health Department letterhead
    problem: str = ""  # why an unreadable report could not be read; it is skipped, and the site build flags it
    set_aside: tuple[SetAside, ...] = ()  # parts of a readable report left off the lists, shown as printed


class Reading(NamedTuple):
    """What reading one report gave."""

    layout: str
    inspections: list[Inspection]
    problem: str = ""  # why it can't be read; it then has no inspections
    set_aside: tuple[SetAside, ...] = ()


@dataclass(frozen=True)
class Rebuilt:
    """Every inspection (deduplicated, tagged) and every report it came from."""

    inspections: tuple[Inspection, ...]
    reports: tuple[Report, ...]


def read_manifest(path: Path) -> dict[str, dict[str, Any]]:
    """Manifest entries by file name; a file listed twice keeps its first entry (first seen)."""
    entries: dict[str, dict[str, Any]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry: dict[str, Any] = json.loads(line)
        entries.setdefault(str(entry["file"]), entry)
    return entries


def report_text(pdf: Path) -> str:
    """All pages' text, pages separated by form feeds."""
    return PAGE_BREAK.join(page_texts(pdf))


def _violation(raw: dict[str, Any]) -> Violation:
    return Violation(
        category=str(raw["category"]),
        item=str(raw["item_title"]),
        rule=str(raw["rule_description"]),
        observation=str(raw["observation"]),
    )


def _from_current(raw: dict[str, Any], report_file: str) -> Inspection:
    return Inspection(
        inspection_id=str(raw["inspection_id_num"]),
        date=str(raw["inspection_date"]),
        kind=str(raw["inspection_type"]),
        status=str(raw["inspection_status"]),
        name=str(raw["establishment_name"]),
        address=str(raw["establishment_address"]),
        permit_number=raw["permit_number"],
        permit_type=raw["permit_type"],
        report_file=report_file,
        page=raw["detail_page"] or raw["summary_page"],
        violations=tuple(_violation(v) for v in raw["violations"]),
        # The parser fills a missing permit line with "Open"; only the city's own words are kept.
        operational_status=raw["operational_status"] if raw["permit_number"] else None,
    )


def permit_line_pages(text: str) -> dict[str, int]:
    """Permit number -> the page (1-based) of the summary table that prints its "Operational Status" line."""
    pages: dict[str, int] = {}
    for number, page in enumerate(text.split(PAGE_BREAK), start=1):
        for match in PERMIT_LINE.finditer(page):
            pages.setdefault(match["permit"], number)
    return pages


def parse_report(pdf: Path) -> Reading:
    """One archived PDF's reading, choosing the parser by its text."""
    text = report_text(pdf)
    if is_legacy(text):
        return Reading(LAYOUT_LEGACY, parse_legacy(text, pdf.name))
    if CURRENT_MARKER not in text:
        LOG.warning("%s: %s, skipped", pdf.name, NO_KNOWN_LAYOUT)
        return Reading(LAYOUT_UNREADABLE, [], NO_KNOWN_LAYOUT)
    if missing := missing_pages(pdf):
        msg = f"{pdf.name}: {missing}"
        raise UnreadablePdfError(msg)
    parsed = InspectionReportParser(pdf).parse()
    inspections = [_from_current(raw, pdf.name) for raw in parsed["inspections"]]
    return Reading(LAYOUT_CURRENT, inspections, set_aside=tuple(parsed["set_aside"]))


def file_problem(pdf: Path) -> str:
    """Why the file can't be trusted before any parsing: missing, or pages out of their printed order; "" if none."""
    if not pdf.is_file():
        return FILE_MISSING
    return misnumbered_page(pdf)


def status_problem(inspections: list[Inspection]) -> str:
    """Names any status the city's table doesn't list: a guess could show a closed place as open; "" if none."""
    words = unlisted(ALBUQUERQUE, (i.status for i in inspections))
    return f"unknown inspection status: {', '.join(map(repr, words))}" if words else ""


def _refused(pdf: Path, problem: str) -> Reading:
    LOG.error("%s skipped: %s", pdf.name, problem)
    return Reading(LAYOUT_UNREADABLE, [], problem)


def _known_words(pdf: Path, reading: Reading) -> Reading:
    problem = status_problem(reading.inspections)
    return _refused(pdf, problem) if problem else reading


def read_report(pdf: Path) -> Reading:
    """One report's reading; one that can't be read is skipped and named, never fatal to the run.

    Why: docs/DESIGN.md#one-bad-report-never-stops-the-site
    """
    try:
        problem = file_problem(pdf)
        return _refused(pdf, problem) if problem else _known_words(pdf, parse_report(pdf))
    except (SummaryLayoutError, UnreadablePdfError) as error:
        return _refused(pdf, str(error))


def _read_entry(settings: Settings, entry: dict[str, Any]) -> Reading:
    """read_report, and a dated current-layout report that reads no inspections is unreadable, not a quiet week."""
    reading = read_report(settings.archive_dir / str(entry["file"]))
    if reading.layout == LAYOUT_CURRENT and not reading.inspections and entry.get("week_end"):
        return Reading(LAYOUT_UNREADABLE, [], EMPTY_SUMMARY)
    return reading


def _order_key(entry: dict[str, Any]) -> tuple[str, str]:
    return (str(entry.get("week_end") or ""), str(entry.get("seen_at") or ""))


def _report(entry: dict[str, Any], reading: Reading) -> Report:
    return Report(
        file=str(entry["file"]),
        sha256=str(entry["sha256"]),
        week_start=entry.get("week_start"),
        week_end=entry.get("week_end"),
        source=str(entry.get("source", "")),
        seen_at=str(entry.get("seen_at", "")),
        layout=reading.layout,
        inspections=len(reading.inspections),
        amended_on=entry.get("amended_on"),
        letterhead=bool(entry.get("letterhead", False)),
        problem=reading.problem,
        set_aside=reading.set_aside,
    )


def _prepare(inspection: Inspection) -> Inspection:
    """Tag violations and show the place under the name people know (DBA), keeping the legal name."""
    name, legal_name = split_dba(inspection.name)
    return replace(
        inspection,
        name=name,
        legal_name=inspection.legal_name or legal_name,
        violations=tuple(tagged(v) for v in inspection.violations),
    )


def _supersede(previous: Inspection | None, current: Inspection) -> Inspection:
    """A later report's version wins; if it changed the status, remember the first status reported."""
    if previous is None or previous.status == current.status:
        return current
    return replace(current, amended_from=previous.amended_from or previous.status)


def _from_feed(record: FeedRecord) -> Inspection:
    """An inspection known only from the status feed: no violation text."""
    return Inspection(
        inspection_id=record.number,
        date=record.date,
        kind=record.kind,
        status=record.status,
        name=record.name,
        address=record.address,
        permit_number=None,
        permit_type=None,
        report_file="",
        page=None,
        legal_name=record.legal_name,
        has_details=False,
        violation_count=record.violations,
        lat=record.lat,
        lng=record.lng,
        time=record.time,
    )


def merge_feed(
    detailed: list[Inspection], records: list[FeedRecord], *, feed_details: bool = False
) -> list[Inspection]:
    """Report inspections gain the feed's coordinates and nothing else.

    With `feed_details`, also add counts, times and feed-only inspections for the audit.
    Why: docs/DESIGN.md#published-sources-outrank-supplementary-data
    """
    by_key = {(r.number, r.date): r for r in records}
    by_address = {normalized_address(r.address): r for r in records if r.lat is not None}
    merged: list[Inspection] = []
    for inspection in detailed:
        match = by_key.pop((inspection.inspection_id, inspection.date), None)
        nearby = match or by_address.get(normalized_address(inspection.address))
        if nearby is not None:
            inspection = replace(inspection, lat=nearby.lat, lng=nearby.lng)  # noqa: PLW2901 - enriching the loop item
        if match is not None and feed_details:
            inspection = replace(inspection, violation_count=match.violations, time=match.time)  # noqa: PLW2901 - enriching the loop item
        merged.append(inspection)
    return merged + [_from_feed(r) for r in by_key.values()] if feed_details else merged


def rebuild(settings: Settings, since: date | None = None, *, feed_details: bool = False) -> Rebuilt:
    """Every archived PDF (oldest week first, later reports win), given the status feed's coordinates.

    With `since`, only inspections on or after that date are kept (the site's 12-month window); without it,
    everything archived and the whole feed.
    """
    entries = sorted(read_manifest(settings.manifest).values(), key=_order_key)
    latest: dict[tuple[str, str], Inspection] = {}
    reports: list[Report] = []
    for entry in entries:
        reading = _read_entry(settings, entry)
        reports.append(_report(entry, reading))
        for inspection in map(_prepare, reading.inspections):
            key = (inspection.inspection_id, inspection.date)
            latest[key] = _supersede(latest.get(key), inspection)
    cutoff = (since or date.min).isoformat()
    detailed = [i for i in latest.values() if i.date >= cutoff]
    merged = merge_feed(detailed, load_records(settings, since or date.min), feed_details=feed_details)
    ordered = sorted(merged, key=lambda i: (i.date, i.name, i.inspection_id))
    return Rebuilt(inspections=tuple(ordered), reports=tuple(reports))
