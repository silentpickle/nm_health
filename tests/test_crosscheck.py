# Copyright (c) 2026 nm_health contributors
"""An inspection is filed only at the place its own detail block names."""

import pytest

from nm_health.ingest.crosscheck import names_place

STRIPES = "STRIPES BURRITO LLC - 2505 WYOMING BLVD NE Food Establishment Class C"


@pytest.mark.parametrize(
    ("heading", "name", "address"),
    [
        pytest.param(STRIPES, "STRIPES BURRITO CO", "2505 WYOMING BLVD NE", id="company_form"),
        pytest.param(
            "X. SERGIOS BAKERY - 2740 WYOMING BLVD NE", "SERGIOS BAKERY", "2740 WYOMING STE #8 BLVD NE", id="unit"
        ),
        pytest.param("TAVERN - 2906A JUAN TABO NE Class B", "TAVERN", "2906A JUAN TABO NE", id="number_letter"),
        pytest.param("CAVEMAN  BURGERS - 1 A ST", "CAVEMAN BURGERS", "1 A ST", id="spacing"),
        pytest.param(
            "Pop Pop\u2019s \u2013 6600 MENAUL BLVD NE, 5500", "Pop Pop's", "6600 MENAUL BLVD NE, 5500", id="typography"
        ),
        pytest.param("7 - 11 - 500 MAIN ST", "7 - 11", "500 MAIN ST", id="name_of_digits"),
        pytest.param(
            "NMR - Wyoming, LLC DBA Dunkin Donuts - 4201 WYOMING BLVD NE",
            "NMR DBA Dunkin Donuts - Wyoming, LLC",
            "4201 WYOMING BLVD NE",
            id="word_order",
        ),
    ],
)
def test_same_place(heading: str, name: str, address: str) -> None:
    """The city's own small differences between its two pages don't count against a place."""
    assert names_place(heading, name, address)


@pytest.mark.parametrize(
    ("name", "address"),
    [
        pytest.param("STRIPES BURRITO LLC", "5211 GIBSON BLVD SE", id="other_address"),
        pytest.param("YASMINES EXPRESS", "2505 WYOMING BLVD NE", id="other_name_same_address"),
        pytest.param("STRIPES BURRITO CO", "250 WYOMING BLVD NE", id="shorter_number"),
    ],
)
def test_other_place(name: str, address: str) -> None:
    """A different address, or a different business at the same address, is not the same place."""
    assert not names_place(STRIPES, name, address)
