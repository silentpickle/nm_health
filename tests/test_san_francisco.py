# Copyright (c) 2026 nm_health contributors
"""San Francisco: the violations its data runs together in one column come apart, with nothing lost."""

import pytest

from nm_health.agencies.record import Finding
from nm_health.agencies.san_francisco import findings

WIPES = "Store wiping cloths in a sanitizing solution."
VERMIN = "Eliminate the infestation, then clean - and sanitize - all surfaces."


@pytest.mark.parametrize(
    ("cited", "expected"),
    [
        pytest.param("", (), id="nothing_cited"),
        pytest.param(f"114259, 114259.1 - {VERMIN}", (Finding(VERMIN, "114259, 114259.1"),), id="one_violation"),
        pytest.param(
            f"114135, 114185.3 [d-e] - {WIPES}, 114101(b, c), 11415 (a, D) - {VERMIN}",
            (Finding(WIPES, "114135, 114185.3 [d-e]"), Finding(VERMIN, "114101(b, c), 11415 (a, D)")),
            id="two_violations",
        ),
        pytest.param(f"- {WIPES}, - {VERMIN}", (Finding(WIPES), Finding(VERMIN)), id="no_numbers"),
        pytest.param(f"Section 114390(b) - {WIPES}", (Finding(WIPES, "114390(b)"),), id="section_word"),
        pytest.param("A note with no dash", (Finding("A note with no dash"),), id="another_layout"),
        pytest.param(f"A note, 114259 - {VERMIN}", (Finding(f"A note, 114259 - {VERMIN}"),), id="unnumbered_start"),
    ],
)
def test_violations_come_apart(cited: str, expected: tuple[Finding, ...]) -> None:
    """Each violation has its own text and section numbers; an unknown layout stays whole."""
    assert findings(cited) == expected
