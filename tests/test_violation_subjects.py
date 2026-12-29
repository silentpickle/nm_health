# Copyright (c) 2026 nm_health contributors
"""Each citation's subject: the commonest wordings in the country as reviewed, and the rules that decide the rest.

After an intended change: uv run python -m tests.test_violation_subjects, then review the diff of the golden file.
"""

from pathlib import Path

import pytest

from nm_health.agencies.subjects import SECTIONS, SECTIONS_BY_SUBJECT, Subject, subject_of

GOLDEN = Path(__file__).parent / "golden" / "violation_subjects.tsv"
FEWEST = 1000  # wordings the golden file holds, at least


def reviewed() -> list[list[str]]:
    """Subject, code and wording of each reviewed citation."""
    return [line.split("\t") for line in GOLDEN.read_text(encoding="utf-8").splitlines()]


def now(code: str, text: str) -> str:
    """The subject as the rules decide it now."""
    subject = subject_of(code, text)
    return subject.value if subject else ""


def test_common_wordings_keep_their_subject() -> None:
    """Every common wording sorts as it did when a person read the list."""
    rows = reviewed()
    assert len(rows) >= FEWEST
    assert [[now(code, text), code, text] for _, code, text in rows] == rows


def test_every_subject_is_in_use() -> None:
    """No subject is there without a common wording under it."""
    assert {subject for subject, *_ in reviewed() if subject} == set(Subject)


@pytest.mark.parametrize(
    ("code", "text", "expected"),
    [
        pytest.param("3-501.16(A)(2)", "Hot and Cold Holding", Subject.TEMPERATURE, id="section_in_code"),
        pytest.param("4 - 602.13", "Nonfood-Contact Surfaces", Subject.CLEANING, id="section_with_spaces"),
        pytest.param("", "6-301.12 Hand Drying Provisions. No towels.", Subject.HANDWASHING, id="section_in_text"),
        pytest.param("3-202.110", "Juice Treated", Subject.SOURCE, id="section_not_its_shorter_neighbour"),
        pytest.param("6-501.111", "Floors dirty", Subject.PESTS, id="section_beats_wording"),
        pytest.param("CHSC 113953.2", "Violation(s) Found", Subject.HANDWASHING, id="california_number"),
        pytest.param("CHSC 100000", "Violation(s) Found", Subject.NOT_STATED, id="california_number_too_low"),
        pytest.param("3717-1-03.4(F)", "Cold holding", Subject.TEMPERATURE, id="state_number_is_no_section"),
        pytest.param("", "Floors: clean; removal of pests", Subject.BUILDING, id="first_named_wins"),
        pytest.param("", "Food storage containers identified", Subject.LABELS, id="longer_of_two_wins"),
        pytest.param("", "X. Chemical - Storage of toxic items", Subject.CHEMICALS, id="after_chapter"),
        pytest.param("", "VII. Protection from Contamination - Utensils", Subject.EQUIPMENT, id="chapter_skipped"),
        pytest.param("", "NON-FOOD CONTACT SURFACES CLEAN", Subject.CLEANING, id="non_food_two_words"),
        pytest.param("", "Hair is improperly restrained", Subject.WORKERS, id="restrained_is_not_trained"),
        pytest.param("", "Design of walls", Subject.BUILDING, id="design_is_not_a_sign"),
        pytest.param("", "Basic violations: 3", Subject.NOT_STATED, id="only_a_count"),
        pytest.param("", "Removal-Frequency", None, id="unknown_wording"),
        pytest.param("", "", None, id="nothing_printed"),
    ],
)
def test_subject_decided(code: str, text: str, expected: Subject | None) -> None:
    """The section number decides, then the subject the wording names first."""
    assert subject_of(code, text) is expected


def test_each_section_listed_once() -> None:
    """Two subjects never claim the same section."""
    listed = [number for numbers in SECTIONS_BY_SUBJECT.values() for number in numbers.split()]
    assert len(listed) == len(SECTIONS)


def update_golden() -> None:
    """Write the subjects the rules give now, for the same wordings."""
    rows = sorted([now(code, text), code, text] for _, code, text in reviewed())
    GOLDEN.write_text("".join("\t".join(row) + "\n" for row in rows), encoding="utf-8")


if __name__ == "__main__":
    update_golden()
