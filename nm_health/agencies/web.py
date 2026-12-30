# Copyright (c) 2026 nm_health contributors
"""The pages as a web app (WSGI), read from the shared database. Run here with `nm-health agencies serve`."""

import re
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import closing
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server
from wsgiref.types import StartResponse, WSGIApplication, WSGIEnvironment

from nm_health.agencies import asked, elsewhere, national, pages, queries
from nm_health.agencies.record import Agency
from nm_health.agencies.registry import AGENCIES
from nm_health.agencies.states import STATES
from nm_health.agencies.subjects import Subject
from nm_health.feed import today_utc
from nm_health.settings import Settings

HTML = "text/html; charset=utf-8"
HERE = Path(__file__).resolve().parent
STYLES = {"/style.css": HERE.parent / "site_static" / "style.css", "/agencies.css": HERE / "agencies.css"}
MAX_PAGE = 100_000


@dataclass(frozen=True)
class Request:
    """What a page needs from the address, and the open database."""

    conn: sqlite3.Connection
    text: str
    page: int
    span: pages.Span
    subject: str
    metros: tuple[elsewhere.Metro, ...]  # the biggest, whether we have them or not

    def listing(self, action: str, wanted: queries.Wanted, *, many_areas: bool = False) -> pages.Listing:
        """The places wanted, with their histories."""
        places = queries.find_places(self.conn, wanted, self.page)
        histories = queries.histories(self.conn, places[: queries.PAGE_SIZE])
        return pages.Listing(places, histories, action, self.text, self.page, wanted.subject, many_areas)

    def missing(self, metros: Iterable[elsewhere.Metro]) -> list[elsewhere.Metro]:
        """Those of the metros whose city we don't have."""
        loaded = [AGENCIES[row["id"]] for row in queries.agencies(self.conn) if row["id"] in AGENCIES]
        return [metro for metro in metros if self._lacks(metro, loaded)]

    def _lacks(self, metro: elsewhere.Metro, loaded: Iterable[Agency]) -> bool:
        areas = [about.area for about in loaded if about.state == metro.state]
        places = {row["state_code"]: row["places"] for row in queries.towns_called(self.conn, metro.town)}
        return elsewhere.is_missing(metro, places.get(metro.state, 0), areas)


@dataclass(frozen=True)
class Answer:
    """A page's title and main content."""

    title: str
    body: str


def _home(request: Request) -> Answer:
    return Answer("Food inspections by state", national.home(queries.agencies(request.conn)))


def _colors(_request: Request) -> Answer:
    return Answer("What the colors mean", national.colors())


def _state(request: Request, code: str) -> Answer | None:
    code = code.upper()
    if code not in STATES:
        return None
    rows = [row for row in queries.agencies(request.conn) if AGENCIES[row["id"]].state == code]
    missing = request.missing(metro for metro in request.metros if metro.state == code)
    return Answer(STATES[code], national.state(code, rows, queries.towns_in(request.conn, code), missing))


def _town(request: Request, code: str, town: str) -> Answer | None:
    code = code.upper()
    who = queries.agencies_in_town(request.conn, code, town)
    if not who:
        return None
    [called] = [row["city"] for row in queries.towns_called(request.conn, town) if row["state_code"] == code]
    wanted = queries.Wanted(text=request.text, state=code, town=town)
    found = request.listing(national.town_url(code, town), wanted, many_areas=len(who) > 1)
    return Answer(f"{called}, {STATES[code]}", national.town(code, called, who, found, request.span))


def _search(request: Request) -> Answer:
    if not request.text:
        return Answer("Search", national.search(pages.Listing([], {}, "/search", "", 0), NOTHING_ASKED, request.span))

    def is_town(town: str, state: str) -> bool:
        ours = any(not state or row["state_code"] == state for row in queries.towns_called(request.conn, town))
        return ours or bool(elsewhere.called(request.metros, town, state))

    said = asked.read(request.text, is_town)
    named = [row for row in queries.towns_called(request.conn, said.town) if said.state in ("", row["state_code"])]
    big = request.missing(elsewhere.called(request.metros, said.town, said.state)) if said.town else []
    wanted = queries.Wanted(text=said.text, state=said.state, near=said.town, rest=said.rest)
    found = request.listing("/search", wanted, many_areas=True)
    answers = national.Answers(said.state or asked.state_named(request.text), named if said.town else [], big)
    return Answer("Search", national.search(found, answers, request.span))


def _agency(request: Request, agency_id: str) -> Answer | None:
    row = queries.agency(request.conn, agency_id)
    if row is None or agency_id not in AGENCIES:
        return None
    about, action = AGENCIES[agency_id], f"/{agency_id}/"
    found = request.listing(action, queries.Wanted(request.text, agency_id, request.subject))
    listing = (
        pages.subjects(agency_id, queries.subject_counts(request.conn, agency_id))
        + pages.places_heading(agency_id, request.subject)
        + pages.search_form(action, request.text, f"Search {about.area}", request.subject)
        + pages.results(found, request.span)
    )
    counts, closures = queries.result_counts(request.conn, agency_id), queries.recent_closures(request.conn, agency_id)
    return Answer(about.area, pages.agency(about, row, counts, closures, listing))


def _place(request: Request, agency_id: str, slug: str) -> Answer | None:
    record = queries.place_record(request.conn, agency_id, slug)
    if record is None or agency_id not in AGENCIES:
        return None
    return Answer(record.place["name"], pages.place(AGENCIES[agency_id], record, request.span))


NOTHING_ASKED = national.Answers("", [], [])
ROUTES: tuple[tuple[re.Pattern[str], Callable[..., Answer | None]], ...] = (
    (re.compile(r"/"), _home),
    (re.compile(r"/search"), _search),
    (re.compile(r"/colors"), _colors),
    (re.compile(r"/in/([a-z]{2})/"), _state),
    (re.compile(r"/in/([a-z]{2})/([a-z0-9-]+)/"), _town),
    (re.compile(r"/([a-z0-9-]+)/"), _agency),
    (re.compile(r"/([a-z0-9-]+)/place/([^/]+)"), _place),
)


def _answer(path: str, request: Request) -> Answer | None:
    for pattern, view in ROUTES:
        matched = pattern.fullmatch(path)
        if matched:
            return view(request, *matched.groups())
    return None


def _page_number(text: str) -> int:
    return min(int(text), MAX_PAGE) if text.isascii() and text.isdigit() else 0


def _subject(text: str) -> str:
    return text if text in set(Subject) else ""


def app(settings: Settings) -> WSGIApplication:
    """The web app over the settings' database."""
    metros_from = (settings.agencies_metros, settings.agencies_sources)

    def respond(environ: WSGIEnvironment, start: StartResponse) -> Iterable[bytes]:
        path = environ.get("PATH_INFO", "/")
        if path in STYLES:
            start("200 OK", [("Content-Type", "text/css; charset=utf-8")])
            return [STYLES[path].read_bytes()]
        query = parse_qs(environ.get("QUERY_STRING", ""))
        text, number = query.get("q", [""])[0].strip(), _page_number(query.get("page", ["0"])[0])
        span = pages.Span(today_utc().date(), settings.strip_weeks, settings.agencies_closure_fresh_days)
        subject, metros = _subject(query.get("about", [""])[0]), elsewhere.metros(*metros_from)
        with closing(queries.open_read_only(settings.agencies_db)) as conn:
            answer = _answer(path, Request(conn, text, number, span, subject, metros))
        status = HTTPStatus.OK if answer else HTTPStatus.NOT_FOUND
        shown = answer or Answer("Not found", '<h1 class="view">Nothing here</h1><p><a href="/">All areas</a></p>')
        start(f"{status.value} {status.phrase}", [("Content-Type", HTML)])
        return [pages.page(settings.site_name, shown.title, shown.body).encode()]

    return respond


def serve(settings: Settings) -> None:
    """Serve on this computer only, until stopped."""
    with make_server("127.0.0.1", settings.agencies_port, app(settings)) as server:
        server.serve_forever()
