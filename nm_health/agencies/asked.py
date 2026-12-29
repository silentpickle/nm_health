# Copyright (c) 2026 nm_health contributors
"""What a search seems to ask for: "mcdonald's phoenix az" is a name, a town and a state.

Why: docs/DESIGN.md#places-by-state-and-town
"""

from collections.abc import Callable
from dataclasses import dataclass

from nm_health.agencies import towns
from nm_health.agencies.states import STATES

BY_NAME = {name.lower().replace(",", ""): code for code, name in STATES.items()} | {"district of columbia": "DC"}
LONGEST = 4  # words in a town's or state's name
IsTown = Callable[[str, str], bool]  # whether a key is a town, in a state ("" for any)


@dataclass(frozen=True)
class Asked:
    """A search, taken apart."""

    text: str  # without the state
    state: str = ""  # its postal code
    town: str = ""  # the key of the town that ends it
    rest: str = ""  # the text before that town


def read(text: str, is_town: IsTown) -> Asked:
    """The town and state a search ends in. A state's name alone stays a word to search for too: "Washington"."""
    words = text.replace(",", " ").split()
    state, size = _state(words, is_town)
    left = words[: len(words) - size]
    if not left:
        return _town(words, "", is_town)
    return _town(left, state, is_town)


def state_named(text: str) -> str:
    """The code of the state whose name is the whole search, or ""."""
    said = " ".join(text.lower().replace(",", " ").split())
    return BY_NAME.get(said, "") or (said.upper() if said.upper() in STATES else "")


def _state(words: list[str], is_town: IsTown) -> tuple[str, int]:
    """The state at the end and how many words name it. Two letters are one only after a town: "take me in" isn't."""
    for size in range(min(LONGEST, len(words)), 0, -1):
        code = BY_NAME.get(" ".join(words[-size:]).lower())
        if code:
            return code, size
    code = words[-1].upper().replace(".", "") if words else ""
    after_town = code in STATES and _town(words[:-1], code, is_town).town
    return (code, 1) if after_town else ("", 0)


def _town(words: list[str], state: str, is_town: IsTown) -> Asked:
    """The longest town at the end of the words."""
    text = " ".join(words)
    for size in range(min(LONGEST, len(words)), 0, -1):
        town = towns.key(" ".join(words[-size:]))
        if town and is_town(town, state):
            return Asked(text, state, town, " ".join(words[:-size]))
    return Asked(text, state)
