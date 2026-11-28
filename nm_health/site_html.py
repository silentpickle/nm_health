# Copyright (c) 2026 nm_health contributors
"""The page frame and the pieces pages share: status chips, week strips, place rows, This-week cards.

Every piece of text goes through `esc`: names, addresses and observations come from PDFs and are untrusted.
"""

import html
import re
from dataclasses import dataclass
from datetime import date, timedelta

from nm_health.model import Inspection, NewsSource
from nm_health.news import NewsLink
from nm_health.news_fold import news_days, news_inspections
from nm_health.rebuild import Rebuilt, Report, permit_line_pages, report_text
from nm_health.settings import Settings
from nm_health.signals import is_closed, is_red
from nm_health.viewmodel import (
    CELL_CLASSES,
    CLOSED_GROUP,
    LEVEL_UNSATISFACTORY,
    MIDDOT,
    RED_GROUP,
    UNSATISFACTORY_GROUP,
    Coverage,
    Place,
    Reopening,
    cell_code,
    closed_text,
    covered_days,
    group_places,
    level,
    maybe_same_text,
    month_ticks,
    news_label,
    nice_date,
    notice_count_text,
    notice_quote,
    plural,
    recent_text,
    reopened_flag,
    reopening_of,
    reports_in_window,
    short_date,
    source_label,
    stated,
    strip_caption,
    strip_cells,
    strip_label,
    strip_start,
)

FONTS_URL = (
    "https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=IBM+Plex+Mono:wght@400;500"
    "&display=swap"
)
EN_DASH = "\u2013"
LEFT_ARROW = "\u2190"
WHERE = f"Albuquerque, NM {MIDDOT} last 12 months"
TABS = (
    ("week", "index.html", "Inspections"),  # This week, with links to Last month and All time
    ("places", "places.html", "Places"),
    ("map", "map.html", "Map"),
    ("data", "data.html", "Data"),
)
ABOUT_TAB = ("about", "about.html", "About")
FOOTER = (
    "Source: City of Albuquerque Environmental Health Department weekly inspection reports, linked beside every "
    "statement. Statuses are shown as the city issued them; inspector observations are quoted as published, with "
    "email addresses and phone numbers removed. Not affiliated with the City of Albuquerque."
)
FOOTER_WITH_NEWS = (
    "Sources: the City of Albuquerque Environmental Health Department's weekly inspection reports and, for weeks whose "
    "report wasn't saved, the Albuquerque Journal's summaries of them, linked beside every statement. Statuses are the "
    "city's words; quotes are as published, with email addresses and phone numbers removed. Not affiliated with the "
    "City of Albuquerque or the Albuquerque Journal."
)
NOINDEX = '<meta name="robots" content="noindex, nofollow">'
PLACE_DIR = "place"
# What we downloaded from the city, published beside the pages so every statement can link to it.
REPORTS_DIR = "reports"  # the weekly PDFs, byte for byte
UNSAFE_FILE_CHARS = re.compile(r"[^A-Za-z0-9-]")
NO_SOURCE = "No city document on file"
SAVED_RECORD = "saved record"
ARCHIVED_COPY = "archived copy"


@dataclass(frozen=True)
class SiteData:
    """Everything the pages are rendered from."""

    settings: Settings
    today: date
    places: list[Place]
    reports: tuple[Report, ...]  # weekly reports ending inside the window
    all_reports: tuple[Report, ...]  # every report in the archive
    week_starts: dict[str, str | None]  # report file -> its week's first day
    covered: Coverage  # dates a weekly report on file covers
    permit_pages: dict[tuple[str, str], int]  # (report file, permit) -> page printing its Operational Status line
    # News articles summarizing weeks in the window (docs/news-links.md); entries the city's reports cover aren't used.
    news_links: tuple[NewsLink, ...] = ()
    city_covered: Coverage = frozenset()  # dates a city weekly report on file covers (`covered` adds news weeks)

    @property
    def total(self) -> int:
        """Inspections in the window."""
        return sum(len(p.inspections) for p in self.places)

    @property
    def with_notes(self) -> int:
        """Inspections with inspector notes on file."""
        return sum(p.with_notes for p in self.places)


def site_data(rebuilt: Rebuilt, settings: Settings, today: date, links: tuple[NewsLink, ...] = ()) -> SiteData:
    """Places from what the weekly reports on file state, and the reports that fall in the window.

    With `links`, news summaries add the inspections of weeks no city report on file covers (news_fold); a news week
    then counts as on file, like a report's week.
    """
    since = today - timedelta(days=settings.window_days)
    city = covered_days(rebuilt.reports)
    news = tuple(link for link in links if any(week.end >= since for week in link.weeks))
    from_news = news_inspections(news, frozenset(map(date.fromisoformat, city)), dict(settings.news_outlets), since)
    places = group_places(stated(rebuilt.inspections, rebuilt.reports) + from_news)
    return SiteData(
        settings=settings,
        today=today,
        places=places,
        reports=reports_in_window(rebuilt.reports, since),
        all_reports=rebuilt.reports,
        week_starts={r.file: r.week_start for r in rebuilt.reports},
        covered=city | news_days(news),
        permit_pages=_permit_pages(settings, places),
        news_links=news,
        city_covered=city,
    )


def _permit_pages(settings: Settings, places: list[Place]) -> dict[tuple[str, str], int]:
    files = sorted({i.report_file for p in places for i in p.inspections if i.operational_status})
    return {
        (name, permit): page
        for name in files
        for permit, page in permit_line_pages(report_text(settings.archive_dir / name)).items()
    }


# ---------- Sources ----------


def unsourced(data: SiteData) -> list[Inspection]:
    """Inspections neither a weekly report on file nor a news summary of one prints: nothing to say about them."""
    return [i for p in data.places for i in p.inspections if not i.report_file and i.news is None]


def used_news(data: SiteData) -> int:
    """How many news summaries the site's statements rest on (those of weeks no city report on file covers)."""
    return len({i.news.url for p in data.places for i in p.inspections if i.news is not None})


def news_links_html(source: NewsSource, up: str = "") -> list[str]:
    """The article, our saved record of it, and an Internet Archive copy when one exists."""
    label = esc(news_label(source))
    links = [
        f'<a href="{esc(source.url)}">{label}</a>',
        f'<a href="{up}{esc(source.saved)}" aria-label="Our saved record of {label}">{SAVED_RECORD}</a>',
    ]
    if source.archived:
        links.append(f'<a href="{esc(source.archived)}" aria-label="Archived copy of {label}">{ARCHIVED_COPY}</a>')
    return links


def source_links(data: SiteData, inspection: Inspection, up: str = "") -> str:
    """A link to the city's own document for one inspection: the weekly PDF, opened at its page."""
    links = []
    if inspection.report_file:
        page = f"#page={inspection.page}" if inspection.page else ""
        label = source_label(inspection, data.week_starts.get(inspection.report_file))
        links.append(f'<a href="{up}{REPORTS_DIR}/{esc(inspection.report_file)}{page}">{esc(label)}</a>')
    if inspection.news is not None:
        links.extend(news_links_html(inspection.news, up))
    return f" {MIDDOT} ".join(links) or f"<span>{NO_SOURCE}</span>"


@dataclass(frozen=True)
class Page:
    """One page before the frame goes round it."""

    title: str
    body: str
    active: str  # which tab is current
    head: str = ""  # extra tags for <head> (stylesheets, scripts)


def esc(text: str) -> str:
    """HTML-escape text for element content and attribute values."""
    return html.escape(text, quote=True)


# ---------- Frame ----------


def _tabs(active: str, up: str) -> str:
    links = [
        f'<a href="{up}{href}"{' aria-current="page"' if key == active else ""}>{label}</a>'
        for key, href, label in (*TABS, ABOUT_TAB)
    ]
    return f'<nav class="tabs" aria-label="Sections">{"".join(links)}</nav>'


def lede(data: SiteData) -> str:
    """The line under the site name, on every page: what the record is, briefly (About has the rest)."""
    city = (
        "Food inspections from the City of Albuquerque's weekly reports, as the city published them, each linked: "
        f"{plural(len(data.reports), 'report', 'reports')} from the last 12 months. The city's own site shows only the "
        "latest week, so this record grows by one report a week."
    )
    if not data.news_links:
        return city
    weeks = plural(used_news(data), "other week", "other weeks")
    return f"{city} For {weeks}, whose report wasn't saved, the Albuquerque Journal's summaries fill in."


def page_html(data: SiteData, page: Page, depth: int = 0) -> str:
    """A whole HTML document; depth is how many folders below the site root the page sits."""
    up = "../" * depth
    name = esc(data.settings.site_name)
    robots = "" if data.settings.indexable else NOINDEX
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
{robots}
<title>{esc(page.title)} {EN_DASH} {name}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="{FONTS_URL}">
<link rel="stylesheet" href="{up}style.css">
{page.head}
</head>
<body>
<a class="skip" href="#view">Skip to content</a>
<div class="wrap">
<header class="mast"><a class="site" href="{up}index.html">{name}</a><span class="where">{WHERE}</span></header>
<p class="lede">{esc(lede(data))}</p>
{_tabs(page.active, up)}
<main id="view">
{page.body}
</main>
<footer>{esc(FOOTER_WITH_NEWS if data.news_links else FOOTER)}</footer>
</div>
</body>
</html>
"""


# ---------- Shared pieces ----------


def chip(status: str) -> str:
    """The city's own status words, in placard colour with a shape cue."""
    return f'<span class="chip {level(status)}">{esc(status)}</span>'


def heading(text: str, count: int) -> str:
    """An h2 with a count beside it."""
    return f'<h2>{esc(text)} <span class="n">{count}</span></h2>'


PASSED_LAST_CLASS = "tp"  # "then passed": a cap on the cell (style.css)


def _cell(code: str, *, passed_last: bool = False) -> str:
    classes = " ".join(c for c in (CELL_CLASSES[code], PASSED_LAST_CLASS if passed_last else "") if c)
    return f'<i class="{classes}"></i>' if classes else "<i></i>"


def strip_html(place: Place, today: date, weeks: int, covered: Coverage, *, big: bool = False) -> str:
    """The week strip, shape-coded, with every dated status in its accessible name; weeks with nothing on file marked."""
    found = strip_cells(place.inspections, today, weeks, covered)
    cells = "".join(_cell(cell_code(c), passed_last=c.passed_last) for c in found)
    size = " big" if big else ""
    label = esc(strip_label(place.inspections, weeks))
    return f'<div class="strip{size}" role="img" aria-label="{label}">{cells}</div>'


STRIP_END_LABEL = "This week"


def strip_axis_html(today: date, weeks: int) -> str:
    """Above a strip, or a list of them: the span in weeks, the first day the left end covers, and 'This week'."""
    ends = f"<span>{nice_date(strip_start(today, weeks).isoformat())}</span><span>{STRIP_END_LABEL}</span>"
    return f'<div class="axis" aria-hidden="true"><span>{esc(strip_caption(weeks))}</span><span class="ends">{ends}</span></div>'


def rows_axis_html(today: date, weeks: int, *, element_id: str = "") -> str:
    """The strip axis lined up over the strip column of a list of place rows (hidden where the strips are)."""
    if not element_id:
        return f'<div class="rowshead">{strip_axis_html(today, weeks)}</div>'
    return f'<div class="rowshead" id="{element_id}" hidden>{strip_axis_html(today, weeks)}</div>'


def months_html(today: date, weeks: int) -> str:
    """Month names under a big strip."""
    spans = "".join(
        f'<span class="q">{text}</span>' if quiet else f"<span>{text}</span>"
        for text, quiet in month_ticks(today, weeks)
    )
    return f'<div class="months" aria-hidden="true">{spans}</div>'


def _key(classes: str, label: str) -> str:
    cell = f'<i class="{classes}"></i>' if classes else "<i></i>"
    return f'<span><span class="k"><span class="strip">{cell}</span></span>{esc(label)}</span>'


def legend_html() -> str:
    """What each strip shape means."""
    keys = (
        ("g", "Approved"),
        ("y", "Conditional approved"),
        ("r", CLOSED_GROUP),
        ("o", UNSATISFACTORY_GROUP),
        ("g so", "Status only (no inspector notes on file)"),
        ("", "No inspection"),
        ("nf", "No report on file"),
        ("y tp", "Passed later that week"),
        ("g p", "Roaches or rodents cited"),
    )
    return f'<div class="legend">{"".join(_key(c, label) for c, label in keys)}</div>'


def place_href(place: Place, up: str = "") -> str:
    """Link to a place's page from a page `up` folders below the root."""
    return f"{up}{PLACE_DIR}/{esc(place.slug)}.html"


def _row_flags(place: Place, covered: Coverage) -> str:
    flags = []
    if place.headline_pests:
        flags.append('<span class="flag">Roaches or rodents cited</span>')
    reopened = reopened_flag(place, covered)
    if reopened:
        flags.append(f'<span class="flag">{esc(reopened)}</span>')
    elif place.closures and not is_red(place.latest.status):
        start = short_date(place.closures[-1].episode.start)
        flags.append(f'<span class="flag">{esc(RED_GROUP)} {start}</span>')
    maybe = maybe_same_text(place)
    if maybe:
        flags.append(f'<span class="flag">{esc(maybe)}</span>')
    return "".join(flags)


def row_html(place: Place, today: date, covered: Coverage, weeks: int, counts: str = "") -> str:
    """One place in a list: name, address, latest status and date, flags, any counts, recent statuses and strip."""
    latest = place.latest
    extra = f'<div class="counts">{esc(counts)}</div>' if counts else ""
    meta = (
        f'<span class="data">{esc(place.address)}</span>{chip(latest.status)}'
        f"<span>{nice_date(latest.date)}</span>{_row_flags(place, covered)}"
    )
    return (
        f'<li><a class="row" href="{place_href(place)}"><div class="info"><div class="nm">{esc(place.name)}</div>'
        f'<div class="meta">{meta}</div>{extra}'
        f'<div class="recent">{esc(recent_text(place.inspections))}</div></div>'
        f"{strip_html(place, today, weeks, covered)}</a></li>"
    )


def plain_row_html(place: Place) -> str:
    """One place in the no-JavaScript list: name, address, latest status and date."""
    latest = place.latest
    return (
        f'<li><a class="row" href="{place_href(place)}"><div class="info"><div class="nm">{esc(place.name)}</div>'
        f'<div class="meta"><span class="data">{esc(place.address)}</span>{chip(latest.status)}'
        f"<span>{nice_date(latest.date)}</span></div></div></a></li>"
    )


def rows_html(rows: list[str]) -> str:
    """A list of place rows."""
    return f'<ul class="rows">{"".join(rows)}</ul>'


def notice_html(place: Place, inspection: Inspection, *, pest: bool) -> str:
    """A This-week card: date, name, address, status, and either the inspector's pest words or the count."""
    quote = notice_quote(place, inspection) if pest else None
    why = f"<q>{esc(quote)}</q>" if quote else f'<span class="quiet">{esc(notice_count_text(inspection))}</span>'
    kind = (" pest" if pest else "") + (" unsat" if level(inspection.status) == LEVEL_UNSATISFACTORY else "")
    return (
        f'<a class="notice{kind}" href="{place_href(place)}#insp-{place.inspections.index(inspection)}">'
        f'<span class="eyebrow">{nice_date(inspection.date)}</span>'
        f'<span class="nm">{esc(place.name)}</span><span class="data muted">{esc(place.address)}</span>'
        f"<span>{chip(inspection.status)}</span>{why}{_since_html(place, inspection)}</a>"
    )


def _since_html(place: Place, inspection: Inspection) -> str:
    """On a closure card: the place reopened since, when and as what, so the card doesn't read as closed today."""
    reopened = reopening_of(place, inspection) if is_closed(inspection.status) else None
    if reopened is None:
        return ""
    when = f"Reopened {short_date(reopened.reopening.date)}"
    status = chip(reopened.reopening.status)
    words = f"{when}, still failing: {status}" if reopened.still_failing else f"{when} as {status}"
    return f'<span class="since">{words}</span>'


STILL_FAILING = "Open again, still failing:"


def _reopening_status(reopened: Reopening) -> str:
    """The reopening result's chip; an Unsatisfactory one says the place is open but still failing."""
    status = chip(reopened.reopening.status)
    return f"{esc(STILL_FAILING)} {status}" if reopened.still_failing else status


def reopened_html(data: SiteData, reopened: Reopening) -> str:
    """A reopened card: reopening date, name, address, the reopening status, how long it was closed, both sources."""
    place, closure, reopening = reopened.place, reopened.closure, reopened.reopening
    failing = " failing" if reopened.still_failing else ""
    sources = (
        f"Closed {short_date(closure.date)}: {source_links(data, closure)}; "
        f"reopened {short_date(reopening.date)}: {source_links(data, reopening)}"
    )
    return (
        f'<div class="notice reopened{failing}"><span class="eyebrow">{nice_date(reopening.date)}</span>'
        f'<a class="nm" href="{place_href(place)}#insp-{place.inspections.index(reopening)}">{esc(place.name)}</a>'
        f'<span class="data muted">{esc(place.address)}</span><span>{_reopening_status(reopened)}</span>'
        f'<span class="quiet">{esc(closed_text(reopened.spell, data.covered))}</span>'
        f'<span class="src">Source: {sources}</span></div>'
    )
