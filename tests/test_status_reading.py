# Copyright (c) 2026 nm_health contributors
"""Every status word on file, and how the site reads it: the whole table, pinned."""

import pytest

from nm_health.signals import is_closed, is_open, is_pass, is_red
from nm_health.viewmodel import level
from tests.test_signals import visit

# (closed or failed, passed, doors shut, doors open, placard level)
Reading = tuple[bool, bool, bool, bool, str]

CLOSED: Reading = (True, False, True, False, "r")
FAILING: Reading = (True, False, False, True, "o")
CONDITIONAL: Reading = (False, True, False, True, "y")
APPROVED: Reading = (False, True, False, True, "g")
NO_GRADE: Reading = (False, False, False, False, "n")

READINGS = {
    "Approved": APPROVED,
    "Approved - Upgrade": APPROVED,
    "Conditional Approved": CONDITIONAL,
    "Unsatisfactory Re-Inspection required": FAILING,
    "Unsatisfactory - Not In Compliance": FAILING,
    "Closure Re-Inspection Required": CLOSED,
    "Closure Re-Inspection required": CLOSED,
    "Immediate Closure": CLOSED,
    "Immediate Closure - Imminent Health Hazard": CLOSED,
    "Unsatisfactory - Immediate Closure": CLOSED,
    "Non-Graded": NO_GRADE,
    # The status feed's own spacing, and a change of case.
    "Closure  Re-Inspection Required": CLOSED,
    "APPROVED": APPROVED,
}


@pytest.mark.parametrize(("status", "expected"), READINGS.items(), ids=READINGS)
def test_status_reading(status: str, expected: Reading) -> None:
    """Each word the city has printed reads as it always has."""
    seen = visit("2026-01-05", status)
    assert (is_red(seen), is_pass(seen), is_closed(seen), is_open(seen), level(seen)) == expected
