# Copyright (c) 2026 nm_health contributors
"""Each agency's real rows are read into the shared record exactly as reviewed (tests/golden/agency_visits.json).

After an intended change: uv run python -m tests.test_agency_readers, then review the diff of the golden file.
"""

import json
import tempfile
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from nm_health.agencies.registry import AGENCIES
from nm_health.statuses import Doors, State, meaning, unlisted
from tests.agency_samples import saved_sample

GOLDEN = Path(__file__).parent / "golden" / "agency_visits.json"


def visits(agency_id: str, folder: Path) -> list[dict[str, Any]]:
    """The sample as read, in plain JSON types."""
    read = AGENCIES[agency_id].read(saved_sample(agency_id, folder))
    plain: list[dict[str, Any]] = json.loads(json.dumps([asdict(visit) for visit in read]))
    return plain


@pytest.mark.parametrize("agency_id", AGENCIES)
def test_reader_matches_golden(agency_id: str, tmp_path: Path) -> None:
    """The agency's real rows read as they did when reviewed."""
    assert visits(agency_id, tmp_path) == json.loads(GOLDEN.read_text(encoding="utf-8"))[agency_id]


@pytest.mark.parametrize("agency_id", AGENCIES)
def test_sample_results_are_listed(agency_id: str, tmp_path: Path) -> None:
    """The sample has inspections, and the table lists all their results."""
    words = [visit["result"] for visit in visits(agency_id, tmp_path)]
    assert words
    assert not unlisted(AGENCIES[agency_id].statuses, words)


@pytest.mark.parametrize("agency_id", AGENCIES)
def test_closed_state_means_closed_doors(agency_id: str) -> None:
    """A closure is closed, and a failing place is never called closed."""
    for word in AGENCIES[agency_id].statuses:
        found = meaning(AGENCIES[agency_id].statuses, word)
        if found.state is State.CLOSED:
            assert found.doors is Doors.CLOSED, word
        if found.state is State.FAILING:
            assert found.doors is not Doors.CLOSED, word


def update_golden() -> None:
    """Write what the readers give now."""
    found = {}
    for agency_id in AGENCIES:
        with tempfile.TemporaryDirectory() as folder:
            found[agency_id] = visits(agency_id, Path(folder))
    GOLDEN.write_text(json.dumps(found, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    update_golden()
