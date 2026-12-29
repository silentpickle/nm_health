# Copyright (c) 2026 nm_health contributors
"""The country, its states and towns, what a search means, and what we say of places we don't have."""

import html
import re
from collections.abc import Callable
from contextlib import closing
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote_plus

import pytest

from nm_health import settings as settings_module
from nm_health.agencies import asked, elsewhere, store, web
from nm_health.agencies.record import Agency, Visit
from nm_health.agencies.registry import AGENCIES
from nm_health.feed import today_utc
from nm_health.settings import Settings
from nm_health.statuses import meaning
from tests.test_agency_pages import MISSING, OK, ask

TODAY = today_utc().date()
FRESH_DAYS = settings_module.load().agencies_closure_fresh_days
MAYBE_OPEN = "it may be open again"
METROS_HELD = 200


def visit(name: str, address: str = "1 Main St", city: str = "", **other: str) -> Visit:
    """A place's only inspection, today unless told otherwise."""
    base = Visit(id=name, place_id=name, name=name, address=address, city=city, date=TODAY.isoformat(), result="Pass")
    return replace(base, **other)  # type: ignore[arg-type]


PENNSYLVANIA = [
    visit("Steel Diner", "1 Oak Ave", "Pittsburgh", result="In Compliance"),
    visit("Grant Grill", "2 Hill Rd", "PITTSBURGH", result="In Compliance"),
    visit("Street Eats", "3 Pittsburgh St", "Erie", result="In Compliance", date="2026-01-01"),
    visit("Lake McDonald's", "4 Elm Dr", "Erie", result="In Compliance"),
]
CALIFORNIA = [visit("Bay Cafe", city="San Francisco"), visit("Erie Lunch", city="San Francisco")]


@pytest.fixture
def made(tmp_path: Path) -> Settings:
    """Two agencies in two states."""
    settings = replace(settings_module.load(), agencies_db=tmp_path / "national.db")
    with closing(store.connect(settings.agencies_db)) as conn:
        store.load(conn, AGENCIES["pennsylvania"], PENNSYLVANIA, "2026-12-29T00:00:00+00:00")
        store.load(conn, AGENCIES["san-francisco"], CALIFORNIA, "2026-12-29T00:00:00+00:00")
    return settings


def names(page: str) -> list[str]:
    """The places a page lists, in order."""
    return [html.unescape(name) for name in re.findall(r'<div class="nm">([^<]+)</div>', page)]


def search(made: Settings, text: str) -> str:
    """The search page's main content for some words."""
    return html.unescape(ask(made, "/search", f"q={quote_plus(text)}")[1].partition("<main")[2])


# ---------- States and towns ----------


def test_state_lists_towns_and_missing_cities(made: Settings) -> None:
    """A state's page links its towns, and names the big cities in it that we lack."""
    page = ask(made, "/in/pa/")[1]
    assert 'href="/in/pa/pittsburgh/">Pittsburgh</a>' in page
    assert "Philadelphia, Pennsylvania" in page
    assert "Houston" not in page


def test_state_with_nothing_says_so(made: Settings) -> None:
    """A state we have nothing from says that, and who posts results there."""
    page = ask(made, "/in/or/")[1]
    assert "We have nothing from Oregon yet." in page
    assert "Oregon Health Authority" in page


def test_town_lists_only_its_places(made: Settings) -> None:
    """One town's page gathers every way of writing it, and searches within it."""
    status, page = ask(made, "/in/pa/pittsburgh/")
    assert status == OK
    assert names(page) == ["Grant Grill", "Steel Diner"]
    assert names(ask(made, "/in/pa/pittsburgh/", "q=grill")[1]) == ["Grant Grill"]


@pytest.mark.parametrize("path", ["/in/zz/", "/in/pa/nowhere/", "/in/or/pittsburgh/", "/in/pa"])
def test_unknown_state_or_town_is_missing(made: Settings, path: str) -> None:
    """A state that isn't one, or a town with no places, is a 404 page."""
    assert ask(made, path)[0] == MISSING


# ---------- Search ----------


def test_town_comes_before_street_of_that_name(made: Settings) -> None:
    """Searching a town lists its places first, then those with the word in a street or name."""
    assert names(search(made, "pittsburgh")) == ["Grant Grill", "Steel Diner", "Street Eats"]


@pytest.mark.parametrize(
    "text", ["mcdonalds erie", "McDonald's Erie", "mcdonald\N{RIGHT SINGLE QUOTATION MARK}s erie pa"]
)
def test_apostrophes_do_not_matter(made: Settings, text: str) -> None:
    """A name is found however its apostrophe is typed, with the town and state said too."""
    assert names(search(made, text)) == ["Lake McDonald's"]


def test_state_in_search_leaves_out_others(made: Settings) -> None:
    """With a state named, only its places are listed."""
    assert names(search(made, "erie")) == ["Lake McDonald's", "Street Eats", "Erie Lunch"]
    assert names(search(made, "erie, pennsylvania")) == ["Lake McDonald's", "Street Eats"]


def test_missing_city_is_named_first(made: Settings) -> None:
    """A big city we don't have is said to be missing, with who inspects there, before anything else."""
    page = search(made, "portland")
    assert "We don't have Portland, Oregon or Portland, Maine yet." in page
    assert page.index("Portland, Oregon") < page.index("No places found")
    assert "Portland, Maine" not in search(made, "portland or")


def test_city_we_have_is_not_missing(made: Settings) -> None:
    """A big city counts as ours when an agency's area names it, however few its places."""
    page = search(made, "san francisco")
    assert "We don" not in page
    assert 'href="/in/ca/san-francisco/"' in page


def test_empty_search_asks_nothing(made: Settings) -> None:
    """The search page with no words is only a box."""
    assert names(search(made, " ")) == []


def _is_town(*known: str) -> Callable[[str, str], bool]:
    return lambda town, state: (
        f"{town} {state}".strip() in known or (not state and any(k.split()[0] == town for k in known))
    )


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("waffle house charlotte nc", asked.Asked("waffle house charlotte", "NC", "charlotte", "waffle house")),
        ("Charlotte, North Carolina", asked.Asked("Charlotte", "NC", "charlotte", "")),
        ("take me in", asked.Asked("take me in")),
        ("charlotte in", asked.Asked("charlotte in")),
        ("pizza north carolina", asked.Asked("pizza", "NC")),
        ("north carolina", asked.Asked("north carolina")),
        ("buffalo wild wings", asked.Asked("buffalo wild wings")),
        ("", asked.Asked("")),
    ],
)
def test_search_taken_apart(text: str, said: asked.Asked) -> None:
    """A town counts only at the end, and two letters are a state only after one of its towns."""
    assert asked.read(text, _is_town("charlotte NC", "buffalo NY")) == said


@pytest.mark.parametrize(
    ("text", "code"), [("ohio", "OH"), ("Washington DC", "DC"), ("washington", "WA"), ("tx", "TX"), ("paris", "")]
)
def test_state_named_alone(text: str, code: str) -> None:
    """A search that is only a state's name leads to it."""
    assert asked.state_named(text) == code


# ---------- What we don't have ----------


def test_every_metro_is_read() -> None:
    """The research tables give 200 metros, each with a city people know and only agencies the other table lists."""
    settings = settings_module.load()
    metros = elsewhere.metros(settings.agencies_metros, settings.agencies_sources)
    assert len(metros) == METROS_HELD
    called = {metro.name for metro in metros}
    assert {"Honolulu", "Boise", "Winston-Salem", "Louisville", "St. Louis"} <= called
    assert not any("/" in name or "Urban" in name for name in called)


@pytest.mark.parametrize(
    ("places", "areas", "missing"),
    [
        (elsewhere.FEWEST - 1, ["Boulder County, Colorado"], True),
        (elsewhere.FEWEST, [], False),
        (0, ["Denver and nearby, Colorado"], False),
        (0, ["Denverton, Colorado"], True),
    ],
)
def test_city_missing_until_enough_places(places: int, areas: list[str], missing: bool) -> None:  # noqa: FBT001 - a table
    """A few food trucks don't make a city ours; an area that names it does."""
    denver = elsewhere.Metro("Denver", "denver", "CO", frozenset(), ("CO",), ())
    assert elsewhere.is_missing(denver, places, areas) == missing


# ---------- Old closures, and what the colours mean ----------


@pytest.mark.parametrize(("days", "greyed"), [(FRESH_DAYS, False), (FRESH_DAYS + 1, True)])
def test_old_closure_greyed_in_lists(tmp_path: Path, days: int, greyed: bool) -> None:  # noqa: FBT001 - a table
    """After two weeks with nothing since, a closure is no longer shown as how the place is."""
    made = replace(settings_module.load(), agencies_db=tmp_path / "shut.db")
    shut = visit("Bay Cafe", city="San Francisco", result="Closure", date=(TODAY - timedelta(days=days)).isoformat())
    with closing(store.connect(made.agencies_db)) as conn:
        store.load(conn, AGENCIES["san-francisco"], [shut], "now")
    listed = ask(made, "/search", "q=bay")[1].partition('<ul class="rows">')[2]
    assert f'<span class="chip {"n" if greyed else "r"}">Closure</span>' in listed
    assert (MAYBE_OPEN in listed) == greyed


def test_our_own_readings_are_marked(tmp_path: Path) -> None:
    """A word the agency doesn't define says that its meaning is ours; one it defines doesn't."""
    made = replace(settings_module.load(), agencies_db=tmp_path / "ours.db")
    with closing(store.connect(made.agencies_db)) as conn:
        store.load(conn, AGENCIES["st-louis"], [visit("A", result="Grade A")], "now")
        store.load(conn, AGENCIES["san-francisco"], [visit("B")], "now")
    assert "Good standing (our reading)" in ask(made, "/st-louis/")[1]
    assert "our reading" not in ask(made, "/san-francisco/")[1]


@pytest.mark.parametrize("about", AGENCIES.values(), ids=AGENCIES)
def test_undefined_words_are_in_the_table(about: Agency) -> None:
    """Every word marked as our reading is one the agency's table lists."""
    assert all(word.casefold() in about.statuses for word in about.undefined)


def test_colors_page_says_letters_differ(made: Settings) -> None:
    """The page shows, letter by letter, which areas give it which colour."""
    page = ask(made, "/colors")[1]
    b_section = page.partition("<h3>B</h3>")[2].partition("<h3>")[0]
    good, _, owed = b_section.partition("Open, fixes owed:")
    assert "Mississippi" in good
    assert "South Carolina" in owed
    assert meaning(AGENCIES["mississippi"].statuses, "B") != meaning(AGENCIES["south-carolina"].statuses, "B")


def test_routes_do_not_hide_an_agency() -> None:
    """No agency's id is a word the site's own addresses use."""
    assert not {"in", "search", "colors"} & AGENCIES.keys()
    assert web.ROUTES
