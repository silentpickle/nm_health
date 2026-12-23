# Copyright (c) 2026 nm_health contributors
"""What a weekly report prints that the site couldn't read for sure: said on the page, as printed, never left out quietly.

Why: docs/DESIGN.md#one-odd-row-never-hides-the-week
"""

from nm_health.ingest.crosscheck import names_place
from nm_health.model import SetAside
from nm_health.rebuild import Report
from nm_health.site_html import EN_DASH, REPORTS_DIR, SiteData, esc
from nm_health.viewmodel import Place, plural, redact, short_date

NOT_LISTED = "couldn't be read for sure, so it isn't in the lists or counts here. As the city printed it:"
MAY_BE_NEWER = "It may be about this place, and newer than the result shown here."


def _item(doubt: SetAside) -> str:
    rows = "".join(f"<li>{esc(redact(row))}</li>" for row in doubt.rows)
    return f"<li><strong>{esc(redact(doubt.printed))}</strong><ul>{rows}</ul></li>"


def _closures(doubts: tuple[SetAside, ...]) -> str:
    count = sum(doubt.closures for doubt in doubts)
    return f", {plural(count, 'closure', 'closures')} among them" if count else ""


def _notice(report: Report, doubts: tuple[SetAside, ...], up: str, note: str = "") -> str:
    week = f"{short_date(report.week_start or '')} {EN_DASH} {short_date(report.week_end or '')}"
    rows = plural(sum(len(doubt.rows) for doubt in doubts), "inspection", "inspections")
    link = f'<a href="{up}{REPORTS_DIR}/{esc(report.file)}">Open the report (PDF)</a>'
    return (
        f'<div class="banner" role="note"><p>Part of the city\'s {week} report ({rows}{_closures(doubts)}) '
        f"{NOT_LISTED}</p><ul>{''.join(map(_item, doubts))}</ul><p>{esc(note)}{' ' if note else ''}{link}</p></div>"
    )


def set_aside_html(data: SiteData, start: str, end: str) -> str:
    """A notice for each report whose week touches start..end and has a part set aside; "" when none has."""
    return "".join(
        _notice(report, report.set_aside, "")
        for report in data.reports
        if report.set_aside and (report.week_start or "") <= end and (report.week_end or "") >= start
    )


def place_note(data: SiteData, place: Place, up: str) -> str:
    """The notice on a place's own page when a part set aside prints its name and address; "" otherwise."""
    found = (
        (report, tuple(doubt for doubt in report.set_aside if names_place(doubt.printed, place.name, place.address)))
        for report in data.reports
    )
    return "".join(_notice(report, doubts, up, MAY_BE_NEWER) for report, doubts in found if doubts)
