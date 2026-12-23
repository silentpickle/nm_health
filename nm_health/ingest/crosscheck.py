# Copyright (c) 2026 nm_health contributors
"""Does an inspection's own detail block name the place the summary table files it under?

Why: docs/DESIGN.md#reading-the-pdfs
"""

import re

from nm_health.identity import name_core

APOSTROPHES = re.compile(r"['\u2018\u2019]")
WORD = re.compile(r"[A-Z0-9]+")
STREET_WORDS = 2  # the street number and the first word of the street: "2505 WYOMING"


def _words(text: str) -> list[str]:
    return WORD.findall(APOSTROPHES.sub("", text.upper()))


def _has_run(words: list[str], run: list[str]) -> bool:
    return any(words[start : start + len(run)] == run for start in range(len(words)))


def names_place(heading: str, name: str, address: str) -> bool:
    """True when the heading above a detail block prints this street number and street, and the name's first word.

    The city's two pages differ in small ways ("CO" and "LLC", a unit left out, words in another order), so the rest
    of the name and address is not compared.
    """
    printed, street = _words(heading), _words(address)[:STREET_WORDS]
    telling = [*name_core(name), *_words(name)][:1]
    return bool(street) and _has_run(printed, street) and all(word in printed for word in telling)
