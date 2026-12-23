# Copyright (c) 2026 nm_health contributors
"""Does an inspection's own detail block agree with the summary table: the place, and whether it was a closure?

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


def _is_closure(result: str) -> bool:
    return "closure" in result.casefold()


def disagreement(name: str, address: str, status: str, heading: str, result: str) -> str:
    """Why a summary row can't be trusted, given its detail block's heading and result; "" when they agree.

    Other results may differ between the two pages (Nov 8-14 2026 has one), and the summary's is kept.
    """
    if not names_place(heading, name, address):
        return f"its detail block is headed {heading!r}"
    if _is_closure(status) != _is_closure(result):
        return f"the summary table says {status!r}, its detail block {result!r}"
    return ""
