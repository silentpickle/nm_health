# Copyright (c) 2026 nm_health contributors
"""The big cities we may not have, and who inspects there: read from the project's own research tables.

Why: docs/DESIGN.md#places-by-state-and-town
"""

import csv
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from nm_health.agencies import towns

FEWEST = 50  # places of a big city below which we don't have it: a county next door may list a few of its food trucks
SHARE = re.compile(r"(.+?) \(\d+%, [^)]+\)(?:; |$)")  # "Houston Health Department (30%, ask first); ..."
NOTHING_FOUND = "nothing found yet"
# Census names that aren't what people call the city, and city names that hold the hyphen it puts between cities.
CENSUS_NAMES = {"Urban Honolulu": "Honolulu", "Boise City": "Boise", "/Jefferson County": ""}
ONE_NAME = {"Winston-Salem": "Winston Salem", "Wilkes-Barre": "Wilkes Barre"}
BETWEEN_CITIES = re.compile(r"--?")
FOR_PROGRAMS = "/api/"  # an address that answers with data, not a page to read
NOT_YET = "posts results online; we haven't added them"
HOW_POSTED = {
    "asks bots to stay out": "posts results online, on a site that asks automated readers like ours to stay out",
    "blocks_scripts": "posts results online, on a site that turns automated readers like ours away",
    "request_only": "gives results on request",
    "none_found": "we haven't found its results online",
    "unknown": "we couldn't tell whether it posts results",
}


@dataclass(frozen=True)
class Inspector:
    """An agency we don't have, and where a reader can go instead."""

    name: str
    state: str
    how: str  # what it does with its results, for people
    url: str  # "" when there is no page to read


@dataclass(frozen=True)
class Metro:
    """One of the 200 biggest metro areas."""

    name: str  # its first city, as people call it
    town: str  # that city's key
    state: str
    others: frozenset[str]  # the keys of the other cities in its name
    states: tuple[str, ...]
    inspectors: tuple[Inspector, ...]


@cache
def metros(metros_csv: Path, sources_csv: Path) -> tuple[Metro, ...]:
    """The metro areas, biggest first, with the agencies found to inspect there."""
    with sources_csv.open(encoding="utf-8", newline="") as file:
        known = {row["agency"]: _inspector(row) for row in csv.DictReader(file)}
    with metros_csv.open(encoding="utf-8", newline="") as file:
        return tuple(_metro(row, known) for row in csv.DictReader(file))


def _inspector(row: Mapping[str, str]) -> Inspector:
    url = "" if FOR_PROGRAMS in row["source"] else row["source"]
    return Inspector(row["agency"], row["state"], HOW_POSTED.get(row["access"], NOT_YET), url)


def _metro(row: Mapping[str, str], known: Mapping[str, Inspector]) -> Metro:
    named, _, codes = row["metro"].rpartition(", ")
    for census, people in (CENSUS_NAMES | ONE_NAME).items():
        named = named.replace(census, people)
    first, *others = BETWEEN_CITIES.split(named)
    found = (name for name in SHARE.findall(row["largest_sources"]) if name != NOTHING_FOUND)
    return Metro(
        name=next((name for name, plain in ONE_NAME.items() if plain == first), first),
        town=towns.key(first),
        state=codes.split("-")[0],
        others=frozenset(map(towns.key, others)),
        states=tuple(codes.split("-")),
        inspectors=tuple(known[name] for name in found),
    )


def called(every: Iterable[Metro], town: str, state: str) -> list[Metro]:
    """The metros whose first city has this key, in the state if one is given; else those that name it at all."""
    here = [metro for metro in every if not state or state in metro.states]
    return [m for m in here if m.town == town] or [m for m in here if town in m.others]


def is_missing(metro: Metro, places: int, areas: Iterable[str]) -> bool:
    """Whether we lack its first city: few places there, and none of the state's loaded areas names it."""
    named = any(f"-{metro.town}-" in f"-{towns.key(area)}-" for area in areas)
    return not named and places < FEWEST
