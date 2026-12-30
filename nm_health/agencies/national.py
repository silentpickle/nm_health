# Copyright (c) 2026 nm_health contributors
"""HTML for the country, its states and towns, and for what we don't have.

Why: docs/DESIGN.md#places-by-state-and-town
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from urllib.parse import quote

from nm_health.agencies.elsewhere import Metro
from nm_health.agencies.pages import OUTSIDE, Span, chip, results, search_form
from nm_health.agencies.pages import Listing as Found
from nm_health.agencies.queries import Rows
from nm_health.agencies.record import Agency
from nm_health.agencies.registry import AGENCIES
from nm_health.agencies.shown import STATE_LABEL
from nm_health.agencies.states import STATES
from nm_health.site_html import EN_DASH, esc, heading
from nm_health.statuses import State, meaning
from nm_health.viewmodel import nice_date

LOOK_FOR = "Name, street, town or zip"
LEAST_SHARE = 0.01  # of the biggest town so called; fewer are food trucks from it, inspected in another state
MOST_TOWNS = 60  # on a state's page; the search finds the rest
NOBODY_FOUND = "We looked for its results online and haven't found any. We may have missed them."
SAYS_NOTHING = "Having no results here says nothing about a place, good or bad."
STATE_MEANS = {
    State.GOOD: "The place passed by the agency's own rules. It may still have had violations.",
    State.FIXES_OWED: "Open, with something to fix, another visit due or a lower grade.",
    State.FAILING: "It failed by the agency's rules. That isn't a closure: only the agency can say a place closed.",
    State.CLOSED: "The agency said the place was closed that day.",
    State.NO_GRADE: "The agency gave no overall result, or one that says neither pass nor fail. We don't guess.",
}
BY_NAME = sorted((name, code) for code, name in STATES.items())
LETTERS = ("A", "B", "C", "D")


@dataclass(frozen=True)
class Answers:
    """What a search is about, beside the places found."""

    state: str  # the code of the state it names; "" for none
    towns: Rows  # the towns it may mean
    missing: Sequence[Metro]  # the big cities it may mean that we don't have


def state_url(code: str) -> str:
    """A state's page."""
    return f"/in/{code.lower()}/"


def town_url(code: str, town: str) -> str:
    """A town's page."""
    return f"{state_url(code)}{quote(town)}/"


def _count(places: int) -> str:
    return f"{places:,} {'place' if places == 1 else 'places'}"


# ---------- Home ----------


def home(agencies: Rows) -> str:
    """Search, then every state: how much we have of it, or that we have nothing."""
    places, inspections = (sum(row[column] for row in agencies) for column in ("places", "inspections"))
    since = min((row["first_day"] for row in agencies), default="")
    by_state: dict[str, int] = {}
    for row in agencies:
        code = AGENCIES[row["id"]].state
        by_state[code] = by_state.get(code, 0) + row["places"]
    links = {code: f'<a href="{state_url(code)}">{esc(name)}</a>' for name, code in BY_NAME}
    have = "".join(
        f'<li>{link} <span class="data">{by_state[code]:,}</span></li>'
        for code, link in links.items()
        if code in by_state
    )
    lack = ", ".join(link for code, link in links.items() if code not in by_state)
    return (
        '<h1 class="view">Food inspections by state</h1>'
        f'<p class="eyebrow">{inspections:,} inspections of {places:,} places since {esc(nice_date(since))}</p>'
        f"{search_form('/search', '', LOOK_FOR)}"
        f"{heading('States', len(by_state))}"
        '<p class="quiet">How many places we have in each. Most states are only partly covered.</p>'
        f'<ul class="states">{have}</ul><h2>Nothing yet</h2><p>{lack}</p>'
    )


# ---------- One state ----------


def state(code: str, agencies: Rows, found: Rows, missing: Sequence[Metro]) -> str:
    """One state: who we have, its towns, and the big cities we lack."""
    name = STATES[code]
    places = sum(row["places"] for row in agencies)
    if not agencies:
        nothing = f"We have nothing from {esc(name)} yet. {SAYS_NOTHING}"
        return f'<h1 class="view">{esc(name)}</h1><p class="note">{nothing}</p>{lacking(missing)}'
    return (
        f'<h1 class="view">{esc(name)}</h1><p class="eyebrow">{_count(places)}</p>'
        f"{search_form('/search', '', LOOK_FOR)}{heading('What we have', len(agencies))}{_agencies(agencies)}"
        f"{lacking(missing)}{_towns(code, found)}"
    )


def _agencies(rows: Rows) -> str:
    listed = "".join(
        f'<tr><td><a href="/{quote(row["id"])}/">{esc(row["area"])}</a></td><td>{esc(row["name"])}</td>'
        f"<td>{row['places']:,}</td><td>{esc(nice_date(row['first_day']))} {EN_DASH} {esc(nice_date(row['last_day']))}"
        "</td></tr>"
        for row in rows
    )
    return (
        '<div class="tablewrap"><table class="datatable"><thead><tr><th>Area</th><th>Inspected by</th><th>Places</th>'
        f"<th>Inspections from</th></tr></thead><tbody>{listed}</tbody></table></div>"
    )


def _towns(code: str, found: Rows) -> str:
    if not found:
        return ""
    listed = "".join(
        f'<li><a href="{town_url(code, row["town"])}">{esc(row["city"])}</a> '
        f'<span class="data">{row["places"]:,}</span></li>'
        for row in found[:MOST_TOWNS]
    )
    more = f'<p class="quiet">The {MOST_TOWNS} with the most places, of {len(found):,}. Search finds the rest.</p>'
    return f'<h2>Towns</h2>{more if len(found) > MOST_TOWNS else ""}<ul class="states">{listed}</ul>'


# ---------- What we don't have ----------


def lacking(missing: Sequence[Metro]) -> str:
    """The big cities we don't have, and who inspects around each."""
    if not missing:
        return ""
    return f"<h2>Not here yet</h2>{''.join(map(_lacking_one, missing))}"


def _lacking_one(metro: Metro) -> str:
    who = "".join(f"<li>{esc(found.name)}: {esc(found.how)}.{_look(found.url)}</li>" for found in metro.inspectors)
    said = f"<p>Who inspects in and around it:</p><ul>{who}</ul>" if who else f"<p>{NOBODY_FOUND}</p>"
    return f'<div class="absent"><h3>{esc(_city(metro))}</h3>{said}</div>'


def _city(metro: Metro) -> str:
    return f"{metro.name}, {STATES[metro.state]}"


def _look(url: str) -> str:
    return f' <a href="{esc(url)}" {OUTSIDE}>Look there</a>' if url else ""


# ---------- One town ----------


def town(code: str, called: str, agencies: Rows, found: Found, span: Span) -> str:
    """One town's places, whoever inspects them."""
    places = sum(row["places"] for row in agencies)
    who = "".join(
        f'<li><a href="/{quote(row["id"])}/">{esc(row["name"])}</a> {row["places"]:,}</li>' for row in agencies
    )
    return (
        f'<div class="place-head"><a href="{state_url(code)}">{esc(STATES[code])}</a>'
        f'<h1 class="view">{esc(called)}, {esc(STATES[code])}</h1></div><p class="eyebrow">{_count(places)}</p>'
        f'<h2>Inspected by</h2><ul class="reports">{who}</ul><h2>Places</h2>'
        f"{search_form(found.action, found.text, f'Search {called}')}{results(found, span)}"
    )


# ---------- Search ----------


def search(found: Found, answers: Answers, span: Span) -> str:
    """The big cities a search names that we lack, the state or towns it names, then every place that matches."""
    form = search_form("/search", found.text, LOOK_FOR)
    listed = results(found, span) if found.text else ""
    return f'<h1 class="view">Search the country</h1>{form}{_absent(answers)}{_means(answers)}{listed}'


def _means(answers: Answers) -> str:
    lacked = {(metro.state, metro.town) for metro in answers.missing}
    ours = [row for row in answers.towns if (row["state_code"], row["town"]) not in lacked]
    most = max((row["places"] for row in ours), default=0)
    states = [f'<a href="{state_url(answers.state)}">{esc(STATES[answers.state])}</a>'] if answers.state else []
    named = [
        f'<a href="{town_url(row["state_code"], row["town"])}">{esc(row["city"])}, {esc(STATES[row["state_code"]])}</a> '
        f'<span class="data">{row["places"]:,}</span>'
        for row in ours
        if row["places"] >= LEAST_SHARE * most
    ]
    listed = "".join(f"<li>{link}</li>" for link in (*states, *named))
    return f'<h2>Go to</h2><ul class="states">{listed}</ul>' if listed else ""


def _absent(answers: Answers) -> str:
    if not answers.missing:
        return ""
    cities = " or ".join(map(_city, answers.missing))
    return f'<p class="note">We don\'t have {esc(cities)} yet. {SAYS_NOTHING}</p>{lacking(answers.missing)}'


# ---------- What the colours mean ----------


def colors() -> str:
    """The five states, and that one letter can mean different things in different places."""
    kinds = "".join(f"<li>{chip(STATE_LABEL[state], state)} {esc(words)}</li>" for state, words in STATE_MEANS.items())
    return (
        '<h1 class="view">What the colors mean</h1>'
        "<p>The words on a result are the agency's own. The color is ours: it sorts every agency's words the same way.</p>"
        f'<ul class="reports">{kinds}</ul>'
        "<h2>The same letter isn't the same everywhere</h2>"
        "<p>Each agency decides what its grades mean, so compare places within one area, not across the country.</p>"
        f"{_letters(AGENCIES.values())}"
    )


def _letters(agencies: Iterable[Agency]) -> str:
    listed = list(agencies)
    return "".join(f"<h3>{letter}</h3><ul>{_one_letter(letter, listed)}</ul>" for letter in LETTERS)


def _one_letter(letter: str, agencies: Iterable[Agency]) -> str:
    areas: dict[State, list[str]] = {state: [] for state in State}
    for about in agencies:
        for word in {letter.casefold(), f"grade {letter}".casefold()} & about.statuses.keys():
            areas[meaning(about.statuses, word).state].append(about.area)
    return "".join(
        f"<li>{chip(letter, state)} {esc(STATE_LABEL[state])}: {esc('; '.join(sorted(found)))}</li>"
        for state, found in areas.items()
        if found
    )
