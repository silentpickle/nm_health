# Copyright (c) 2026 nm_health contributors
"""Which town a place is in, written one way, even where the agency runs street and town together.

Why: docs/DESIGN.md#places-by-state-and-town
"""

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property

from nm_health.agencies.states import STATES

# What may follow a town: " PA 15022", or ", New York" after a comma only, since "Port Washington" is a town.
STATE_NAMES = "|".join(name for code, name in STATES.items() if code != "DC")
STATE_AND_ZIP = re.compile(rf"(, *({STATE_NAMES})|[, ]+({'|'.join(STATES)}))\.?( [\d-]+)?$", re.IGNORECASE)
MOST_WORDS = 4  # in a town's name: "Upper Saint Clair Township"
MOSTLY = 0.6  # the share of a zip's addresses with this ending where a street stops just before it
ENOUGH = 3  # addresses of a zip that must give the longer of two endings: "Big Beaver", not "Beaver"
SOME = 0.1  # and their share of those that give the shorter
SAINTS = {"ST", "ST.", "SAINT"}
STREETS = {
    *(
        "ALLEY",
        "ALT",
        "ALY",
        "AV",
        "AVE",
        "AVENUE",
        "BLVD",
        "BOULEVARD",
        "BYPASS",
        "CIR",
        "CIRCLE",
        "COURT",
        "CR",
        "CT",
    ),
    *(
        "DR",
        "DRIVE",
        "EXPRESSWAY",
        "EXPY",
        "EXT",
        "EXTENSION",
        "FL",
        "FLOOR",
        "FREEWAY",
        "FWY",
        "HIGHWAY",
        "HWY",
        "LANE",
        "LN",
        "LOOP",
    ),
    *("PARKWAY", "PIKE", "PK", "PKWY", "PL", "PLACE", "PLAZA", "PLZ", "RD", "ROAD", "ROUTE", "RT", "RTE", "SQ"),
    *("SQUARE", "STE", "STREET", "SUITE", "TER", "TERRACE", "TPKE", "TRAIL", "TRL", "TURNPIKE", "UNIT", "WAY"),
    *SAINTS,
}
DIRECTIONS = {"N", "S", "E", "W", "NE", "NW", "SE", "SW"}
# These start a town only right after a street's own word: "72 ST MIAMI" and "HWY 80 EAST TROY" are streets.
MAYBE_STREET = {*SAINTS, "NORTH", "SOUTH", "EAST", "WEST"}
NOT_IN_A_NAME = re.compile(r"[\d#&(),/\[\]]|^.$")
AFTER_NUMBER = 2  # "108 N OKLAHOMA": a direction or number this early starts the street, rather than ends it
CAPITALS = re.compile(r"\bMc([a-z])|'S\b")  # what str.title gets wrong in "McKinney" and "King's Mountain"
SHORT = {"st": "saint", "ste": "sainte", "ft": "fort", "mt": "mount"}
SHORT_WAYS = {"n": "north", "s": "south", "e": "east", "w": "west"}
NOT_KEY = re.compile(r"[^a-z0-9]+")
Words = tuple[str, ...]


@dataclass(frozen=True)
class Line:
    """An address that runs street and town together, and its zip."""

    words: Words
    zip: str

    def ending(self, size: int) -> tuple[str, Words]:
        """The last words, with the zip they are found in."""
        return self.zip, self.words[-size:]

    def before(self, size: int) -> str:
        """The word just before the last words; "" when that is all of the street."""
        at = len(self.words) - size - 1
        return self.words[at].rstrip(".,") if at > 0 else ""

    def stops_before(self, size: int) -> bool:
        """Whether a street stops just before the last words."""
        word = self.before(size)
        numbered = word in DIRECTIONS or word[-1:].isdigit()
        return word in STREETS or (numbered and len(self.words) - size > AFTER_NUMBER)


def _line(address: str, zip_code: str) -> Line:
    return Line(tuple(_street_and_town(address).upper().split()), zip_code)


def _street_and_town(address: str) -> str:
    return STATE_AND_ZIP.sub("", address.strip())


class Reader:
    """Reads towns off an agency's addresses: the words that follow the end of one street after another."""

    def __init__(self, addresses: Iterable[tuple[str, str]]) -> None:
        """Take every address and its zip, so each can be read by what the others show."""
        self.lines = {_line(*address) for address in addresses}

    @cached_property
    def endings(self) -> Counter[tuple[str, Words]]:
        """How many addresses of a zip end in the same words."""
        return Counter(line.ending(n) for line in self.lines for n in _sizes(line))

    @cached_property
    def stops(self) -> Counter[tuple[str, Words]]:
        """How many of those have a street stopping just before the words."""
        return Counter(line.ending(n) for line in self.lines for n in _sizes(line) if line.stops_before(n))

    @cached_property
    def known(self) -> set[Words]:
        """The towns that enough addresses give."""
        found = Counter(self._shared(line) for line in self.lines)
        return {town for town, count in found.items() if town and count >= ENOUGH}

    def split(self, address: str, zip_code: str) -> tuple[str, str]:
        """The street and the town; the whole address and "" when nothing shows where the street stops."""
        line = _line(address, zip_code)
        listed = (line.words[-n:] for n in reversed(_sizes(line)) if line.words[-n:] in self.known)
        found = self._shared(line) or next(listed, ())
        if not found:
            return address, ""
        words = _street_and_town(address).split()
        return " ".join(words[: -len(found)]).rstrip(" ,"), tidy(" ".join(words[-len(found) :]))

    def _shared(self, line: Line) -> Words:
        """The longest ending that can be a town's name and that, in its zip, mostly follows a street."""
        best = 0
        for size in _sizes(line):
            if self._can_be_town(line, size) and (not best or self._often_enough(line, size, best)):
                best = size
        return line.words[-best:] if best else ()

    def _can_be_town(self, line: Line, size: int) -> bool:
        words, first = line.words[-size:], line.words[-size]
        if first in DIRECTIONS or any(NOT_IN_A_NAME.search(word) or word in STREETS - SAINTS for word in words):
            return False
        if first in MAYBE_STREET and line.before(size) not in STREETS:
            return False
        return self.stops[line.ending(size)] >= MOSTLY * self.endings[line.ending(size)]

    def _often_enough(self, line: Line, size: int, best: int) -> bool:
        count = self.endings[line.ending(size)]
        return count >= ENOUGH and count >= SOME * self.endings[line.ending(best)]


def _sizes(line: Line) -> range:
    """How many of its last words an address can give to the town, and still have a street."""
    return range(1, min(MOST_WORDS, len(line.words) - 1) + 1)


def tidy(city: str) -> str:
    """'ST LOUIS, MO' and 'St Louis' as one: no state, and capitals only where names have them."""
    name = " ".join(STATE_AND_ZIP.sub("", city.strip(" ,.")).strip(" ,.").split())
    if any(letter.isdigit() for letter in name):
        return ""
    titled = name.title() if name in (name.upper(), name.lower()) else name
    return CAPITALS.sub(lambda found: f"Mc{found[1].upper()}" if found[1] else "'s", titled)


def key(town: str) -> str:
    """The same for "St. Louis", "ST LOUIS" and "Saint Louis": 'saint-louis'. It names the town in addresses."""
    words = NOT_KEY.sub(" ", town.lower().replace("'", "")).split()
    if len(words) > 1 and words[0] in SHORT_WAYS:
        words[0] = SHORT_WAYS[words[0]]
    return "-".join(SHORT.get(word, word) if n < len(words) - 1 else word for n, word in enumerate(words))


def one_writing(towns: Iterable[str]) -> dict[str, str]:
    """How each town is most often written, by its key."""
    counts = Counter(town for town in towns if town)
    return {key(town): town for town, _ in sorted(counts.items(), key=lambda found: found[1])}


def searchable(words: str) -> str:
    """Words as a search compares them: "McDonald's" and "mcdonalds" are one."""
    return words.lower().replace("'", "").replace("\N{RIGHT SINGLE QUOTATION MARK}", "")
