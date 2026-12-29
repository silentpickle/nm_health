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

from nm_health.agencies import pages, queries
from nm_health.agencies.registry import AGENCIES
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
    subject: str = ""

    def listing(self, action: str, places: queries.Rows) -> pages.Listing:
        """The places found, with their histories."""
        shown = places[: queries.PAGE_SIZE]
        return pages.Listing(places, queries.histories(self.conn, shown), action, self.text, self.page, self.subject)


@dataclass(frozen=True)
class Answer:
    """A page's title and main content."""

    title: str
    body: str


def _home(request: Request) -> Answer:
    return Answer("All areas", pages.home(queries.agencies(request.conn)))


def _search(request: Request) -> Answer:
    found = queries.find_places(request.conn, request.text, "", request.page) if request.text else []
    return Answer("Search", pages.search(request.listing("/search", found), request.span))


def _agency(request: Request, agency_id: str) -> Answer | None:
    row = queries.agency(request.conn, agency_id)
    if row is None or agency_id not in AGENCIES:
        return None
    about, action = AGENCIES[agency_id], f"/{agency_id}/"
    found = queries.find_places(request.conn, request.text, agency_id, request.page, request.subject)
    listing = (
        pages.subjects(agency_id, queries.subject_counts(request.conn, agency_id))
        + pages.places_heading(agency_id, request.subject)
        + pages.search_form(action, request.text, f"Search {about.area}", request.subject)
        + pages.results(request.listing(action, found), request.span)
    )
    counts, closures = queries.result_counts(request.conn, agency_id), queries.recent_closures(request.conn, agency_id)
    return Answer(about.area, pages.agency(about, row, counts, closures, listing))


def _place(request: Request, agency_id: str, slug: str) -> Answer | None:
    record = queries.place_record(request.conn, agency_id, slug)
    if record is None or agency_id not in AGENCIES:
        return None
    return Answer(record.place["name"], pages.place(AGENCIES[agency_id], record, request.span))


ROUTES: tuple[tuple[re.Pattern[str], Callable[..., Answer | None]], ...] = (
    (re.compile(r"/"), _home),
    (re.compile(r"/search"), _search),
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

    def respond(environ: WSGIEnvironment, start: StartResponse) -> Iterable[bytes]:
        path = environ.get("PATH_INFO", "/")
        if path in STYLES:
            start("200 OK", [("Content-Type", "text/css; charset=utf-8")])
            return [STYLES[path].read_bytes()]
        query = parse_qs(environ.get("QUERY_STRING", ""))
        text, number = query.get("q", [""])[0].strip(), _page_number(query.get("page", ["0"])[0])
        span, subject = pages.Span(today_utc().date(), settings.strip_weeks), _subject(query.get("about", [""])[0])
        with closing(queries.open_read_only(settings.agencies_db)) as conn:
            answer = _answer(path, Request(conn, text, number, span, subject))
        status = HTTPStatus.OK if answer else HTTPStatus.NOT_FOUND
        shown = answer or Answer("Not found", '<h1 class="view">Nothing here</h1><p><a href="/">All areas</a></p>')
        start(f"{status.value} {status.phrase}", [("Content-Type", HTML)])
        return [pages.page(settings.site_name, shown.title, shown.body).encode()]

    return respond


def serve(settings: Settings) -> None:
    """Serve on this computer only, until stopped."""
    with make_server("127.0.0.1", settings.agencies_port, app(settings)) as server:
        server.serve_forever()
