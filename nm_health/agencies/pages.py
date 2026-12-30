# Copyright (c) 2026 nm_health contributors
"""HTML for the pages that cover every agency, in the site's own styles."""

import sqlite3
from dataclasses import dataclass
from datetime import date
from urllib.parse import quote, urlencode

from nm_health.agencies import shown
from nm_health.agencies.queries import PAGE_SIZE, PlaceRecord, Rows
from nm_health.agencies.record import Agency
from nm_health.agencies.registry import AGENCIES
from nm_health.agencies.shown import STATE_LABEL
from nm_health.agencies.subjects import Subject
from nm_health.model import Inspection
from nm_health.signals import closed_spells
from nm_health.site_html import (
    EN_DASH,
    FONTS_URL,
    NOINDEX,
    esc,
    heading,
    legend_html,
    months_html,
    rows_axis_html,
    strip_axis_html,
    strip_html,
)
from nm_health.statuses import State
from nm_health.viewmodel import LEVEL_BY_STATE, nice_date, plural

FOOTER = (
    "Results are each agency's own words, from its published data, with email addresses and phone numbers removed. "
    "A result says what an inspector found that day, not how the place is now. Not affiliated with any agency."
)
ABOUT_SUBJECTS = (
    "How many places were cited under a rule about each subject. The agency's rules are its own; the subjects are ours. "
    "A rule about pests also covers gaps that could let them in, so a citation doesn't mean any were seen."
)
CLOSURES = "Closures on file"
NOTHING_SINCE = "No later result on file; it may be open again"
OUR_READING = "our reading"
UNDEFINED = f'<p class="quiet">The agency doesn\'t define the words marked "{OUR_READING}".</p>'
COLORS = '<p class="quiet"><a href="/colors">What the colors mean</a></p>'
OUTSIDE = 'target="_blank" rel="noopener noreferrer"'


@dataclass(frozen=True)
class Span:
    """Today, and how far back things count."""

    today: date
    weeks: int
    closure_fresh_days: int  # after this long, a closure with nothing after it no longer says how the place is


@dataclass(frozen=True)
class Listing:
    """One page of places found, their histories, and how to ask for the pages beside it."""

    places: Rows  # one more than a page holds means there are more
    histories: dict[tuple[str, str], Rows]
    action: str
    text: str
    number: int
    subject: str = ""  # only places cited under a rule about it
    many_areas: bool = False  # so each place names its own

    def link(self, number: int) -> str:
        """Another page of the same places."""
        asked = {"q": self.text} | ({"about": self.subject} if self.subject else {})
        return f"{self.action}?{urlencode({**asked, 'page': number})}"


def page(site_name: str, title: str, body: str) -> str:
    """A whole HTML document."""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
{NOINDEX}
<title>{esc(title)} {EN_DASH} {esc(site_name)}</title>
<link rel="stylesheet" href="{FONTS_URL}">
<link rel="stylesheet" href="/style.css">
<link rel="stylesheet" href="/agencies.css">
</head>
<body>
<a class="skip" href="#view">Skip to content</a>
<div class="wrap">
<header class="mast"><a class="site" href="/">{esc(site_name)}</a><span class="where">All agencies, local preview</span></header>
<main id="view">
{body}
</main>
<footer>{esc(FOOTER)}</footer>
</div>
</body>
</html>
"""


def chip(result: str, state: str) -> str:
    """The agency's own words in the colour of what they mean."""
    return f'<span class="chip {LEVEL_BY_STATE[State(state)]}">{esc(result)}</span>'


def _place_url(agency_id: str, slug: str) -> str:
    return f"/{quote(agency_id)}/place/{quote(slug)}"


def _where(row: sqlite3.Row) -> str:
    return ", ".join(part for part in (row["address"], row["city"]) if part)


def search_form(action: str, text: str, label: str, subject: str = "") -> str:
    """A search box that works without scripts."""
    kept = f'<input type="hidden" name="about" value="{esc(subject)}">' if subject else ""
    return (
        f'<form class="search" role="search" action="{esc(action)}">{kept}'
        f'<input type="search" name="q" value="{esc(text)}" aria-label="{esc(label)}" placeholder="{esc(label)}">'
        "</form>"
    )


def _is_old(day: str, span: Span) -> bool:
    """Whether a closure is old enough that the place has probably reopened."""
    return (span.today - date.fromisoformat(day)).days > span.closure_fresh_days


def _latest(row: sqlite3.Row, span: Span) -> str:
    """The newest result and its day. An old closure with nothing after it is greyed: it isn't how the place is now."""
    day = f"<span>{esc(nice_date(row['latest_day']))}</span>"
    if row["state"] == State.CLOSED and _is_old(row["latest_day"], span):
        return f"{chip(row['latest_result'], State.NO_GRADE)}{day}<span>{NOTHING_SINCE}</span>"
    return f"{chip(row['latest_result'], row['state'])}{day}"


def _place_row(row: sqlite3.Row, history: tuple[Inspection, ...], span: Span, *, with_area: bool) -> str:
    area = f"<span>{esc(row['area'])}</span>" if with_area else ""
    return (
        f'<li><a class="row" href="{_place_url(row["agency"], row["slug"])}"><div class="info">'
        f'<div class="nm">{esc(row["name"])}</div><div class="meta"><span class="data">{esc(_where(row))}</span>'
        f"{_latest(row, span)}{area}"
        f"<span>{esc(plural(row['inspections'], 'inspection', 'inspections'))}</span></div></div>"
        f"{strip_html(history, span.today, span.weeks)}</a></li>"
    )


def results(found: Listing, span: Span) -> str:
    """One page of places, with links to the pages beside it."""
    if not found.places:
        return '<p class="quiet">No places found.</p>'
    rows = "".join(
        _place_row(row, _history(row, found.histories), span, with_area=found.many_areas)
        for row in found.places[:PAGE_SIZE]
    )
    number = found.number
    links = [("Newer", number - 1)] * (number > 0) + [("Older", number + 1)] * (len(found.places) > PAGE_SIZE)
    paging = " ".join(f'<a href="{esc(found.link(n))}">{label}</a>' for label, n in links)
    axis = rows_axis_html(span.today, span.weeks)
    return f'{axis}<ul class="rows">{rows}</ul><p class="more">{paging}</p>'


def _history(row: sqlite3.Row, histories: dict[tuple[str, str], Rows]) -> tuple[Inspection, ...]:
    return shown.inspections(AGENCIES[row["agency"]], histories[row["agency"], row["id"]])


def _closure(agency_id: str, row: sqlite3.Row) -> str:
    after = (
        f"Next result on file: {chip(row['later_result'], row['later_state'])} {esc(nice_date(row['later_day']))}"
        if row["later_day"]
        else "No later inspection on file"
    )
    return (
        f'<div class="notice"><span class="eyebrow">{esc(nice_date(row["day"]))}</span>'
        f'<a class="nm" href="{_place_url(agency_id, row["slug"])}">{esc(row["name"])}</a>'
        f'<span class="data muted">{esc(_where(row))}</span>'
        f"<span>{chip(row['result'], State.CLOSED.value)}</span>"
        f'<span class="quiet">{after}</span></div>'
    )


def subjects(agency_id: str, counts: Rows) -> str:
    """What places were cited for, each subject leading to those places; nothing for an agency that doesn't say."""
    if not counts:
        return ""
    rows = "".join(
        f'<li><a href="{cited_url(agency_id, row["subject"])}">{esc(row["subject"])}</a> {row["places"]:,}</li>'
        for row in counts
    )
    return f'<h2>What was cited</h2><p class="quiet">{esc(ABOUT_SUBJECTS)}</p><ul class="reports">{rows}</ul>'


def cited_url(agency_id: str, subject: str) -> str:
    """The agency's places cited under a rule about the subject."""
    return f"/{quote(agency_id)}/?{esc(urlencode({'about': subject}))}#places"


def places_heading(agency_id: str, subject: str) -> str:
    """Over the list of places: all of them, or those cited about one subject and the way back."""
    if not subject:
        return '<h2 id="places">Places</h2>'
    return (
        f'<h2 id="places">Places cited: {esc(subject)}</h2><p><a href="/{quote(agency_id)}/#places">All places</a></p>'
    )


def _result(about: Agency, counted: sqlite3.Row) -> str:
    """A result word, how often it was given and what its colour says."""
    label = STATE_LABEL[State(counted["state"])]
    ours = f" ({OUR_READING})" if counted["result"] in about.undefined else ""
    return (
        f"<li>{chip(counted['result'], counted['state'])} {counted['count']:,} "
        f'<span class="quiet">{esc(label + ours)}</span></li>'
    )


def agency(about: Agency, row: sqlite3.Row, counts: Rows, closures: Rows, listing: str) -> str:
    """One agency: what its data covers, its results, newest closures, then what was cited and its places."""
    caution = f'<p class="note">{esc(about.caution)}</p>' if about.caution else ""
    tally = "".join(_result(about, row) for row in counts)
    undefined = UNDEFINED if any(row["result"] in about.undefined for row in counts) else ""
    shut = "".join(_closure(about.id, c) for c in closures)
    lead = f"{heading('Newest closures', len(closures))}<div class='lead'>{shut}</div>" if closures else ""
    days = f"{nice_date(row['first_day'])} {EN_DASH} {nice_date(row['last_day'])}"
    return (
        f'<h1 class="view">{esc(about.area)}</h1>'
        f'<p class="eyebrow">{row["inspections"]:,} inspections of {row["places"]:,} places, {esc(days)}</p>'
        f'<p class="src">Source: <a href="{esc(about.page_url)}" {OUTSIDE}>{esc(about.name)}</a></p>'
        f'{caution}<h2>Results</h2>{COLORS}<ul class="reports">{tally}</ul>{undefined}{lead}{listing}'
    )


def _finding(row: sqlite3.Row) -> str:
    serious = '<span class="tag hot">serious</span> ' if row["serious"] else ""
    code = f' <span class="vc">{esc(row["code"])}</span>' if row["code"] else ""
    note = f'<blockquote class="obs">{esc(row["note"])}</blockquote>' if row["note"] else ""
    known = row["subject"] and row["subject"] != Subject.NOT_STATED
    subject = f' <span class="tag">{esc(row["subject"])}</span>' if known else ""
    return f'<li>{serious}<span class="vt">{esc(row["text"])}</span>{code}{subject}{note}</li>'


def _inspection(row: sqlite3.Row, found: Rows) -> str:
    level = LEVEL_BY_STATE[State(row["state"])]
    score = f"<span>Score {esc(row['score'])}</span>" if row["score"] else ""
    source = f'<p class="src"><a href="{esc(row["link"])}" {OUTSIDE}>Check the source</a></p>' if row["link"] else ""
    cited = f'<ul class="vio">{"".join(map(_finding, found))}</ul>' if found else ""
    return (
        f'<li class="{level}"><div class="when"><span class="d">{esc(nice_date(row["day"]))}</span> '
        f"{chip(row['result'], row['state'])} <span>{esc(row['kind'])}</span> {score}</div>{cited}{source}</li>"
    )


def _record(about: Agency, history: tuple[Inspection, ...], span: Span) -> str:
    """The year at a glance, and each closure with what opened the place again."""
    spells = reversed(closed_spells(history))
    closures = "".join(f'<div class="closed">{esc(shown.closure_text(spell))}</div>' for spell in spells)
    note = f'<div class="quiet">{shown.SOONER}</div>'
    facts = f'<dl class="fact"><dt>{CLOSURES}</dt><dd>{closures}{note}</dd></dl>' if closures else ""
    return (
        f'<section class="record" aria-label="The year at a glance">{strip_axis_html(span.today, span.weeks)}'
        f"{strip_html(history, span.today, span.weeks, big=True)}{months_html(span.today, span.weeks)}"
        f"{legend_html(shown.legend(about))}{COLORS}{facts}</section>"
    )


def place(about: Agency, record: PlaceRecord, span: Span) -> str:
    """One place's history, newest first."""
    row = record.place
    where = ", ".join(part for part in (_where(row), row["zip"]) if part)
    items = "".join(_inspection(i, record.findings.get(i["id"], [])) for i in record.inspections)
    return (
        f'<div class="place-head"><a href="/{quote(about.id)}/">{esc(about.area)}</a>'
        f'<h1 class="view">{esc(row["name"])}</h1><p class="addr">{esc(where)}</p></div>'
        f"{_record(about, shown.inspections(about, record.inspections), span)}"
        f"{heading('Inspections in the last 12 months', len(record.inspections))}"
        f'<ol class="timeline">{items}</ol>'
    )
