# Copyright (c) 2026 nm_health contributors
"""Sites where every page is one big form, and every button sends the whole page back (ASP.NET Web Forms)."""

import json
import re
import time
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from functools import cached_property
from http.cookiejar import CookieJar
from urllib.parse import urlencode

import lxml.html
from lxml.html import HtmlElement

from nm_health.agencies.collect import TRUST, Row, Saver, SourceError, patiently
from nm_health.feed import today_utc

LINE_BREAK = "\u2028"
UNDESCRIBED = "{} violations the report counts but doesn't describe: {}"
CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # invisible, sometimes pasted into a note; lxml won't write them
Form = Mapping[str, str]


class WrongPageError(ConnectionError):
    """The site answered with another page than the button's. Like a lost connection, it is worth another try."""


def lines(cell: HtmlElement) -> list[str]:
    """The lines the cell prints, without the blank ones."""
    for line_break in cell.iter("br"):
        line_break.tail = LINE_BREAK + CONTROLS.sub(" ", line_break.tail or "")
    printed = (" ".join(line.split()) for line in CONTROLS.sub(" ", cell.text_content()).split(LINE_BREAK))
    return [line for line in printed if line]


def words(cell: HtmlElement) -> str:
    """All the cell prints, on one line."""
    return " ".join(lines(cell))


@dataclass(frozen=True)
class Page:
    """One answer from a site."""

    url: str
    body: bytes

    @cached_property
    def tree(self) -> HtmlElement:
        """The page as elements."""
        return lxml.html.document_fromstring(self.body.decode())

    def filled(self) -> dict[str, str]:
        """What the page's form holds, which a button sends back."""
        return dict(self.tree.forms[0].form_values())


class Session[P: Page]:
    """One visitor: some sites remember what they showed, so its answers share their cookies."""

    def __init__(self, saver: Saver, user_agent: str, shown: type[P]) -> None:
        """Start with no cookies."""
        self.saver = saver
        self.user_agent = user_agent
        self.shown = shown
        secure = urllib.request.HTTPSHandler(context=TRUST)
        self.opener = urllib.request.build_opener(secure, urllib.request.HTTPCookieProcessor(CookieJar()))

    def ask(self, url: str, form: Form | None = None, check: Callable[[P], None] | None = None) -> P:
        """The page at this address, or what it answers to the form; asked for again when check finds it wrong."""

        def checked() -> P:
            page = self._answer(url, form)
            if check:
                check(page)
            return page

        page = patiently(checked)
        time.sleep(self.saver.pause_seconds)
        return page

    def _answer(self, url: str, form: Form | None) -> P:
        return self._send(url, None if form is None else urlencode(form).encode())

    def _send(self, url: str, form: bytes | None) -> P:
        request = urllib.request.Request(url, form, {"User-Agent": self.user_agent})  # noqa: S310 - callers give https
        with self.opener.open(request, timeout=self.saver.timeout_seconds) as answer:
            return self.shown(answer.geturl(), answer.read())


def once(saver: Saver, name: str, source: str, ask: Callable[[], list[Row]]) -> list[Row]:
    """The rows ask() gives, saved as `name`, unless an earlier fetch saved them."""
    body = saver.reuse(source, name)
    if body is None:
        body = json.dumps(ask()).encode()
        saver.keep(body, name, source)
    return list(json.loads(body))


def once_shown(
    saver: Saver, name: str, source: str, ask: Callable[[], list[Row]], shown: Callable[[list[Row]], bool]
) -> list[Row]:
    """`once`, for a page that may lag behind the list that led to it: until it shows what was listed, ask daily."""
    lagging = f"{name.removesuffix('.json')}-not-yet-{today_utc().date()}.json"
    for saved in (name, lagging):
        body = saver.reuse(source, saved)
        if body is not None:
            return list(json.loads(body))
    rows = ask()
    saver.keep(json.dumps(rows).encode(), name if shown(rows) else lagging, source)
    return rows


def expect_all(where: str, got: int, total: int) -> None:
    """Stop when we hold another number of rows than the site says it has."""
    if got != total:
        msg = f"{where}: got {got} rows and the site says {total}"
        raise SourceError(msg)


def expect_at_least(what: str, listed: int, counted: int) -> None:
    """A report listing more than it counts has a slip in its count; one listing fewer may hide a violation from us."""
    if listed < counted:
        expect_all(what, listed, counted)
