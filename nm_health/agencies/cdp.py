# Copyright (c) 2026 nm_health contributors
"""Custom Data Processing's public sites, which several health departments share: every page is one big form.

Why: docs/DESIGN.md#many-agencies-one-database
"""

import json
import re
import time
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from http.cookiejar import CookieJar
from urllib.parse import urlencode

import lxml.html
from lxml.html import HtmlElement

from nm_health.agencies.collect import TRUST, Row, Saver, SourceError, patiently

SITE = "https://public.cdpehs.com"
CONTENT = "ctl00$PageContent$"  # the site puts this before the name of every field and button
POSTBACK = "__doPostBack("
US_DATE = "%m/%d/%Y"
SESSION = re.compile(r"\(S\((\w+)\)\)")  # Salt Lake's part of the site names the session in its addresses
LINE_BREAK = "\u2028"
CELLS = ("td", "th")
Cells = dict[str, HtmlElement]


def lines(cell: HtmlElement) -> list[str]:
    """The lines the cell prints, without the blank ones."""
    for line_break in cell.iter("br"):
        line_break.tail = LINE_BREAK + (line_break.tail or "")
    printed = (" ".join(line.split()) for line in cell.text_content().split(LINE_BREAK))
    return [line for line in printed if line]


def words(cell: HtmlElement) -> str:
    """All the cell prints, on one line."""
    return " ".join(lines(cell))


def button(cell: HtmlElement) -> str:
    """The name of the button in the cell; "" when it has none."""
    pressed = (str(link.get("href")) for link in cell.iter("a") if POSTBACK in str(link.get("href")))
    return next((script.split("'")[1].removeprefix(CONTENT) for script in pressed), "")


def _cells(row: HtmlElement) -> list[HtmlElement]:
    return [cell for cell in row if cell.tag in CELLS]


class WrongPageError(ConnectionError):
    """The site answered with another page than the button's. Like a lost connection, it is worth another try."""


@dataclass(frozen=True)
class Page:
    """One answer from the site."""

    url: str
    body: bytes

    @cached_property
    def tree(self) -> HtmlElement:
        """The page as elements."""
        return lxml.html.document_fromstring(self.body.decode())

    @property
    def total(self) -> int:
        """How many rows the whole list has."""
        return self._pager("_TotalItems")

    @property
    def pages(self) -> int:
        """How many pages the whole list has."""
        return self._pager("_TotalPages")

    def _pager(self, name: str) -> int:
        [printed] = [node for node in self.tree.iter("span") if str(node.get("id")).endswith(name)]
        return int(words(printed).replace(",", "") or 0)

    def choice(self, label: str) -> str:
        """What the page sends for this choice in one of its menus."""
        return next(str(option.get("value")) for option in self.tree.iter("option") if words(option) == label)

    def table(self, heading: str) -> Iterator[Cells]:
        """The rows of the table with this column heading: each cell under its heading, the last under a wide one."""
        heads = (row for row in self.tree.iter("tr") if heading in map(words, _cells(row)))
        head = next(heads, None)
        if head is None:
            return
        headings = [words(cell) for cell in _cells(head) for _ in range(int(cell.get("colspan") or 1))]
        for row in head.itersiblings("tr"):
            cells = _cells(row)
            if len(cells) == len(headings):
                yield dict(zip(headings, cells, strict=True))

    def facts(self) -> dict[str, str]:
        """What the page prints as a label and its value, side by side."""
        pairs = (_cells(row) for row in self.tree.iter("tr") if row.find(".//table") is None)
        return {words(pair[0]): words(pair[1]) for pair in pairs if len(pair) == len(("label", "value"))}


class Session:
    """One visitor: the site remembers what it showed, so each answer depends on the page the button is on."""

    def __init__(self, saver: Saver) -> None:
        """Start with no cookies."""
        self.saver = saver
        self.named = ""  # the session as the last answer's address names it
        secure = urllib.request.HTTPSHandler(context=TRUST)
        self.opener = urllib.request.build_opener(secure, urllib.request.HTTPCookieProcessor(CookieJar()))

    def open(self, path: str) -> Page:
        """The page at this path."""
        return self._ask(f"{SITE}/{path}", None)

    def press(self, page: Page, name: str, typed: Mapping[str, str] | None = None) -> Page:
        """What the page's button gives, after typing into its fields."""
        return self._ask(page.url, _filled(page, typed or {}) | {"__EVENTTARGET": CONTENT + name})

    def press_for(self, page: Page, name: str, label: str, value: str) -> Page:
        """What the button gives, which must show this fact: the site sometimes answers with a page without it."""
        return self._ask(page.url, _filled(page, {}) | {"__EVENTTARGET": CONTENT + name}, (label, value))

    def press_picture(self, page: Page, name: str) -> Page:
        """What a button that is a picture gives; a browser sends where on it the click fell."""
        return self._ask(page.url, _filled(page, {f"{name}.x": "1", f"{name}.y": "1"}))

    def _ask(self, url: str, filled: Mapping[str, str] | None, fact: tuple[str, str] | None = None) -> Page:
        page = patiently(lambda: self._answer(url, filled, fact))
        time.sleep(self.saver.pause_seconds)
        return page

    def _answer(self, url: str, filled: Mapping[str, str] | None, fact: tuple[str, str] | None) -> Page:
        before = self.named
        here = SESSION.sub(f"(S({before}))", url)
        page = self._send(here, None if filled is None else urlencode(filled).encode())
        self.named = "".join(SESSION.findall(page.url))
        if filled is not None and self.named != before:  # it began another session, where older pages still work
            msg = f"{url}: the site dropped our session"
            raise WrongPageError(msg)
        if fact:
            _expect(page, *fact)
        return page

    def _send(self, url: str, form: bytes | None) -> Page:
        request = urllib.request.Request(url, form, {"User-Agent": self.saver.user_agent})  # noqa: S310 - https above
        with self.opener.open(request, timeout=self.saver.timeout_seconds) as answer:
            return Page(answer.geturl(), answer.read())


def _filled(page: Page, typed: Mapping[str, str]) -> dict[str, str]:
    form = page.tree.forms[0]
    return {**dict(form.form_values()), **{CONTENT + name: value for name, value in typed.items()}}


def once(saver: Saver, name: str, source: str, ask: Callable[[], list[Row]]) -> list[Row]:
    """The rows ask() gives, saved as `name`, unless an earlier fetch saved them."""
    body = saver.reuse(source, name)
    if body is None:
        body = json.dumps(ask()).encode()
        saver.keep(body, name, source)
    return list(json.loads(body))


def expect_all(where: str, got: int, total: int) -> None:
    """Stop when we hold another number of rows than the site says it has."""
    if got != total:
        msg = f"{where}: got {got} rows and the site says {total}"
        raise SourceError(msg)


def _expect(page: Page, label: str, value: str) -> None:
    shown = page.facts().get(label, "")
    if shown != value:
        msg = f"pressed the button for {value!r} and was shown {shown!r}"
        raise WrongPageError(msg)
