# Copyright (c) 2026 nm_health contributors
"""The one shape every agency's inspections are read into."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Saver
from nm_health.statuses import StatusTable


@dataclass(frozen=True)
class Finding:
    """One thing an inspection cited."""

    text: str  # the rule or item, as the agency prints it
    code: str = ""
    note: str = ""  # the inspector's own words
    serious: bool = False  # the agency's own flag (critical, priority, major)


@dataclass(frozen=True)
class Visit:
    """One inspection as the agency's data states it."""

    id: str
    place_id: str  # the agency's own number for the place
    name: str
    address: str
    date: str  # ISO yyyy-mm-dd
    result: str  # the agency's own word; its status table says what it means
    kind: str = ""
    city: str = ""
    zip: str = ""
    lat: float | None = None
    lng: float | None = None
    score: str = ""
    order: str = ""  # sorts visits on one day, when the agency says which came first
    link: str = ""  # where a reader can check this inspection
    findings: tuple[Finding, ...] = ()


def never(_visit: Visit) -> bool:
    """For an agency whose site keeps its history: an inspection that vanishes was withdrawn, so ours goes too."""
    return False


def always(_visit: Visit) -> bool:
    """For an agency whose site shows only the latest or recent inspections."""
    return True


@dataclass(frozen=True)
class Agency:
    """Who inspects, where, what its words mean, and how its data is fetched and read."""

    id: str  # its folder and address, e.g. "south-carolina"
    name: str
    area: str  # what it covers, for people
    state: str  # its postal code (states.py)
    page_url: str  # the agency's own page for people
    statuses: StatusTable
    fetch: Callable[[Saver, date], None]  # save the originals for inspections since the date
    read: Callable[[Path], Iterable[Visit]]  # read the saved originals
    ids_are_slugs: bool = False  # its place ids already read like "acapulco-taco-840-san-mateo-blvd-se"
    caution: str = ""  # what this agency's data does not say
    undefined: tuple[str, ...] = ()  # result words it doesn't define, so what `statuses` says of them is our reading
    rolls_off: Callable[[Visit], bool] = never  # whether its site stops showing such an inspection after a while
