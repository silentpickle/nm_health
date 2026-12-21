# Copyright (c) 2026 nm_health contributors
"""The status tables: words the table doesn't list are caught, and the ones we write ourselves are listed."""

from pathlib import Path

import pytest

from nm_health import rebuild as rebuild_module
from nm_health.model import Inspection
from nm_health.news_fold import DAY_ORDER
from nm_health.rebuild import LAYOUT_CURRENT, LAYOUT_UNREADABLE, read_report
from nm_health.statuses import ALBUQUERQUE, NO_GRADE, meaning, unlisted
from tests.test_rebuild import inspection

NEW_WORD = "Permit Suspended"


def _report_with(monkeypatch: pytest.MonkeyPatch, *statuses: str) -> tuple[str, list[Inspection], str]:
    """read_report on a stand-in report that prints these statuses."""
    found = [inspection(status, "week.pdf") for status in statuses]
    monkeypatch.setattr(rebuild_module, "file_problem", lambda _pdf: "")
    monkeypatch.setattr(rebuild_module, "parse_report", lambda _pdf: (LAYOUT_CURRENT, found))
    return read_report(Path("week.pdf"))


def test_new_word_unlisted() -> None:
    """A word the table lacks is named once, and carries no claim about the doors."""
    assert unlisted(ALBUQUERQUE, ["Approved", NEW_WORD, "closure  re-inspection required", NEW_WORD]) == [NEW_WORD]
    assert meaning(ALBUQUERQUE, NEW_WORD) == NO_GRADE


def test_new_word_skips_report(monkeypatch: pytest.MonkeyPatch) -> None:
    """A report with an unknown status is left out and says which word, rather than showing the place as ungraded."""
    layout, inspections, problem = _report_with(monkeypatch, "Approved", NEW_WORD)
    assert (layout, inspections) == (LAYOUT_UNREADABLE, [])
    assert NEW_WORD in problem


def test_known_words_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """Listed words, in any case or spacing, leave the report readable."""
    layout, inspections, problem = _report_with(monkeypatch, "Approved", "CLOSURE  Re-Inspection required")
    assert (layout, len(inspections), problem) == (LAYOUT_CURRENT, 2, "")


def test_journal_statuses_listed() -> None:
    """The city statuses given to newspaper entries are words the city's table has."""
    assert unlisted(ALBUQUERQUE, DAY_ORDER) == []
