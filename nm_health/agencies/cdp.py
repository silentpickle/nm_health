# Copyright (c) 2026 nm_health contributors
"""Custom Data Processing's public sites, which several health departments share: every page is one big form.

Why: docs/DESIGN.md#many-agencies-one-database
"""

import json
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError
from nm_health.agencies.forms import Form, WrongPageError, words

SITE = "https://public.cdpehs.com"
CONTENT = "ctl00$PageContent$"  # the site puts this before the name of every field and button
POSTBACK = "__doPostBack("
US_DATE = "%m/%d/%Y"
SESSION = re.compile(r"\(S\((\w+)\)\)")  # Salt Lake's part of the site names the session in its addresses
CELLS = ("td", "th")
Cells = dict[str, HtmlElement]


def button(cell: HtmlElement) -> str:
    """The name of the button in the cell; "" when it has none."""
    pressed = (str(link.get("href")) for link in cell.iter("a") if POSTBACK in str(link.get("href")))
    return next((script.split("'")[1].removeprefix(CONTENT) for script in pressed), "")


def _cells(row: HtmlElement) -> list[HtmlElement]:
    return [cell for cell in row if cell.tag in CELLS]


@dataclass(frozen=True)
class Page(forms.Page):
    """One answer from the site."""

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


class Session(forms.Session[Page]):
    """One visitor: the site remembers what it showed, so each answer depends on the page the button is on."""

    def __init__(self, saver: Saver) -> None:
        """Start with no cookies."""
        super().__init__(saver, saver.user_agent, Page)
        self.named = ""  # the session as the last answer's address names it

    def open(self, path: str) -> Page:
        """The page at this path."""
        return self.ask(f"{SITE}/{path}")

    def press(self, page: Page, name: str, typed: Mapping[str, str] | None = None) -> Page:
        """What the page's button gives, after typing into its fields."""
        return self.ask(page.url, _filled(page, typed or {}) | {"__EVENTTARGET": CONTENT + name})

    def press_for(self, page: Page, name: str, label: str, value: str) -> Page:
        """What the button gives, which must show this fact: the site sometimes answers with a page without it."""
        pressed = _filled(page, {}) | {"__EVENTTARGET": CONTENT + name}
        return self.ask(page.url, pressed, lambda shown: _expect(shown, label, value))

    def press_picture(self, page: Page, name: str) -> Page:
        """What a button that is a picture gives; a browser sends where on it the click fell."""
        return self.ask(page.url, _filled(page, {f"{name}.x": "1", f"{name}.y": "1"}))

    def _answer(self, url: str, form: Form | None) -> Page:
        before = self.named
        page = super()._answer(SESSION.sub(f"(S({before}))", url), form)
        self.named = "".join(SESSION.findall(page.url))
        if form is not None and self.named != before:  # it began another session, where older pages still work
            msg = f"{url}: the site dropped our session"
            raise WrongPageError(msg)
        return page


def _filled(page: Page, typed: Mapping[str, str]) -> dict[str, str]:
    return {**page.filled(), **{CONTENT + name: value for name, value in typed.items()}}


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
