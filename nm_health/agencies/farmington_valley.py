# Copyright (c) 2026 nm_health contributors
"""Farmington Valley Health District, Connecticut: each town's page of food ratings.

The district gives no place number, so a place is known by town, name, address and, where one has several, kitchen.
"""

import re
import sys
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import replace
from datetime import date
from functools import partial
from pathlib import Path

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, slugged, text
from nm_health.agencies.forms import Page, WrongPageError, lines
from nm_health.agencies.record import Agency, Visit, always
from nm_health.feed import today_utc
from nm_health.statuses import FIXES_OWED, GOOD, Doors, Meaning, State, status_table

# The meanings are the district's own, under "Ratings and Meanings".
RATINGS_URL = "https://fvhd.org/environmental-health/food/food-ratings/"
PAUSE_SECONDS = 2.0
TOWNS = (
    "avon",
    "barkhamsted",
    "canton",
    "colebrook",
    "east-granby",
    "farmington",
    "granby",
    "hartland",
    "new-hartford",
    "simsbury",
)
ITEMS = "//div[contains(concat(' ', @class, ' '), ' accordion-item ')]"
# A date may have stray blanks in it: "7 /23/2026".
RATING = re.compile(
    r"(?P<current>current rating:? ?)?(?P<rating>[A-Z]{1,2}) ?[\u2013\u2014-] ?(?P<day>\d[\d ]*/[\d ]+/[\d ]+)",
    re.IGNORECASE,
)
PRINTED_CURRENT = re.compile(r"current rating:?\s*[A-Z]{1,2}\s*[\u2013\u2014-]", re.IGNORECASE)
CURRENT = "current rating"
HISTORY = "history"
FILES = "town"
MONTHS = range(1, 13)

STATUSES = status_table(
    {
        "A": GOOD,  # Excellent
        "B": GOOD,  # Good: only minor, non-critical issues
        "C": FIXES_OWED,  # Fair: meets basic requirements, with noticeable violations
        "U": Meaning(State.FAILING, Doors.UNKNOWN),  # Unsatisfactory: the district doesn't say it shuts
    }
)


def fetch(saver: Saver, since: date) -> None:
    """Save every town's ratings dated since then."""
    session = forms.Session(replace(saver, pause_seconds=PAUSE_SECONDS), saver.user_agent, Page)
    today = today_utc().date()
    for town in TOWNS:
        name = f"{FILES}-{town}-{today}.json"
        forms.once(saver, name, _town_url(town), partial(_town, session, town, since))


def _town_url(town: str) -> str:
    return f"{RATINGS_URL}{town}/"


def _town(session: forms.Session[Page], town: str, since: date) -> list[Row]:
    url = _town_url(town)
    page = session.ask(url, check=partial(_expect_town, url=url))
    rows = _ratings(page, town)
    for row in rows:
        if not row["Date"]:
            sys.stderr.write(f"farmington valley: {town}: {row['Name']} has an impossible date; left out\n")
    return [row for row in rows if row["Date"] and date.fromisoformat(row["Date"]) >= since]


def _expect_town(page: Page, url: str) -> None:
    if not page.tree.xpath(f"//link[@rel='canonical'][@href='{url}']"):
        msg = f"{url}: was shown another page"
        raise WrongPageError(msg)


def _ratings(page: Page, town: str) -> list[Row]:
    """Every rating on the town's page, checked against the current ratings the page prints."""
    items = page.tree.xpath(ITEMS)
    if not items:
        msg = f"{_town_url(town)}: no places"
        raise SourceError(msg)
    printed = len(PRINTED_CURRENT.findall(page.tree.text_content()))
    found = [row for item in items for row in _item(item, town)]
    forms.expect_all(f"{_town_url(town)} current ratings", sum(row["Current"] for row in found), printed)
    return [{column: value for column, value in row.items() if column != "Current"} for row in found]


def _item(item: HtmlElement, town: str) -> list[Row]:
    """One place: its name, address, then each kitchen's current rating and history."""
    name = " ".join(item.xpath("string(./a/span)").split())
    printed = [line for paragraph in item.xpath(".//p") for line in lines(paragraph)]
    if not name or len(printed) < len(("address", "rating")) or RATING.fullmatch(printed[0]):
        msg = f"{_town_url(town)}: can't read the place {name!r}: {printed}"
        raise SourceError(msg)
    place = {"Town": town, "Name": name, "Address": printed[0]}
    rows: list[Row] = []
    kitchen = ""
    for line, following in zip(printed[1:], [*printed[2:], ""], strict=True):
        found = RATING.fullmatch(line)
        if found:
            rows.append(place | {"Kitchen": kitchen} | _rating(found))
        elif line.casefold() != HISTORY:
            kitchen = _kitchen(line, following, f"{_town_url(town)}: {name}")
    if not any(row["Current"] for row in rows):
        msg = f"{_town_url(town)}: {name} has no current rating"
        raise SourceError(msg)
    return rows


def _rating(found: re.Match[str]) -> Row:
    return {"Rating": found["rating"].upper(), "Date": _day(found["day"]), "Current": bool(found["current"])}


def _day(printed: str) -> str:
    """'7 /23/2026' -> '2026-07-23'; "" for a day no calendar has, such as 8/72/2025."""
    month, dom, year = (int(part) for part in printed.replace(" ", "").split("/"))
    if month not in MONTHS or dom not in range(1, monthrange(year, month)[1] + 1):
        return ""
    return date(year, month, dom).isoformat()


def _kitchen(line: str, following: str, where: str) -> str:
    """A line that names a kitchen is one followed by its current rating; any other line is a surprise."""
    if not following.casefold().startswith(CURRENT):
        msg = f"{where}: unknown line {line!r}"
        raise SourceError(msg)
    return line.rstrip(":")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per dated rating."""
    ids: dict[str, int] = {}
    for row in saved_rows(folder, FILES):
        town, kitchen = text(row, "Town"), text(row, "Kitchen")
        name = " - ".join(filter(None, (text(row, "Name"), kitchen)))
        place = slugged(town, name, text(row, "Address"))
        visit_id = f"{place}/{row['Date']}"
        ids[visit_id] = ids.get(visit_id, 0) + 1
        yield Visit(
            id=visit_id if ids[visit_id] == 1 else f"{visit_id}/{ids[visit_id]}",
            place_id=place,
            name=name,
            address=text(row, "Address"),
            city=town.replace("-", " ").title(),
            date=row["Date"],
            result=text(row, "Rating"),
            link=_town_url(town),
        )


AGENCY = Agency(
    id="farmington-valley-ct",
    name="Farmington Valley Health District",
    area="Ten towns in Connecticut's Farmington Valley",
    state="CT",
    page_url=RATINGS_URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    rolls_off=always,
    caution=(
        "The district gives a letter rating only, with no violations, and doesn't mark closures. A U, its lowest, "
        "doesn't say whether the place stayed open."
    ),
)
