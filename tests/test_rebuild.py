# Copyright (c) 2026 nm_health contributors
"""Rebuild: every archived PDF, oldest first, later reports win; then the SQLite file the CLI reads."""

import json
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest

from nm_health import rebuild as rebuild_module
from nm_health.database import write_database
from nm_health.db.local_store import LocalStore
from nm_health.feed import FeedRecord
from nm_health.identity import split_dba, strip_city
from nm_health.ingest.summary import SummaryLayoutError
from nm_health.model import Inspection, Violation
from nm_health.rebuild import (
    EMPTY_SUMMARY,
    LAYOUT_CURRENT,
    LAYOUT_UNREADABLE,
    NO_KNOWN_LAYOUT,
    Reading,
    merge_feed,
    parse_report,
    permit_line_pages,
    read_manifest,
    read_report,
    rebuild,
)
from nm_health.settings import Settings
from tests.test_archive import make_settings

ARCHIVE = Path(__file__).resolve().parent.parent / "data" / "archive"
EXPECTED_REPORT_INSPECTIONS = {
    "2025-01-27_2025-01-31_d4feb78541ce.pdf": 35,
    "2026-09-20_2026-09-26_4526d9bed974.pdf": 80,
    "2026-10-25_2026-10-31_0e0b9708501f.pdf": 64,
}


@pytest.fixture
def files_on_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    """For tests whose manifests name made-up files and stub the parser: skip the file-level checks."""
    monkeypatch.setattr(rebuild_module, "file_problem", lambda _pdf: "")


def write_manifest(settings: Settings, entries: list[dict[str, str]]) -> None:
    """A manifest with the given entries (plus a blank line, which is ignored)."""
    settings.manifest.write_text("\n".join(json.dumps(e) for e in entries) + "\n\n", encoding="utf-8")


def inspection(status: str, report_file: str) -> Inspection:
    """The same inspection (ID and date) as some report states it."""
    return Inspection(
        inspection_id="PT0000001",
        date="2026-10-29",
        kind="Routine Food Establishment Inspection",
        status=status,
        name="TEST CAFE",
        address="100 CENTRAL AVE SW",
        permit_number="PT0000001",
        permit_type="Food Establishment",
        report_file=report_file,
        page=1,
        violations=(Violation("Pest Control", "Removing Dead or Trapped", "", "Observed roaches."),),
    )


def test_manifest_keeps_first_entry_per_file(tmp_path: Path) -> None:
    """A file archived twice keeps the time it was first seen."""
    settings = make_settings(tmp_path)
    first = {"file": "a.pdf", "seen_at": "2026-01-01"}
    write_manifest(settings, [first, {"file": "a.pdf", "seen_at": "2026-02-02"}])
    assert read_manifest(settings.manifest) == {"a.pdf": first}


@pytest.mark.usefixtures("files_on_hand")
def test_later_report_wins(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An amended re-issue (later week_end/seen_at) replaces the earlier statement of the same inspection."""
    settings = make_settings(tmp_path)
    write_manifest(
        settings,
        [
            {"file": "amended.pdf", "sha256": "b", "week_end": "2026-10-31", "seen_at": "2026-11-04"},
            {"file": "first.pdf", "sha256": "a", "week_end": "2026-10-31", "seen_at": "2026-11-02"},
        ],
    )
    statuses = {"first.pdf": "Approved", "amended.pdf": "Unsatisfactory Re-Inspection required"}
    monkeypatch.setattr(
        rebuild_module,
        "parse_report",
        lambda pdf: Reading(LAYOUT_CURRENT, [inspection(statuses[pdf.name], pdf.name)]),
    )

    rebuilt = rebuild(settings)

    (only,) = rebuilt.inspections
    assert (only.status, only.report_file) == ("Unsatisfactory Re-Inspection required", "amended.pdf")
    assert only.violations[0].tags == ("roaches", "pest_control")
    assert [r.file for r in rebuilt.reports] == ["first.pdf", "amended.pdf"]


def test_unknown_layout_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A PDF that is neither layout yields no inspections and is reported as unreadable."""
    monkeypatch.setattr(rebuild_module, "report_text", lambda _pdf: "a menu, not an inspection report")
    assert parse_report(tmp_path / "menu.pdf") == Reading(LAYOUT_UNREADABLE, [], NO_KNOWN_LAYOUT)


LAYOUT_PROBLEM = "week.pdf: Row above a column header is not 'NAME - ADDRESS': 'Page 1 of 22'"


def refuse(pdf: Path) -> Reading:
    """A parse that meets a layout it does not know."""
    raise SummaryLayoutError(LAYOUT_PROBLEM.replace("week.pdf", pdf.name))


@pytest.mark.usefixtures("files_on_hand")
def test_unreadable_report_skipped_and_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report the summary reader refuses yields no inspections and the reason, instead of stopping the run."""
    monkeypatch.setattr(rebuild_module, "parse_report", refuse)
    assert read_report(tmp_path / "week.pdf") == Reading(LAYOUT_UNREADABLE, [], LAYOUT_PROBLEM)


@pytest.mark.usefixtures("files_on_hand")
def test_unknown_layout_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A PDF that is neither layout is named as such."""
    monkeypatch.setattr(rebuild_module, "report_text", lambda _pdf: "a menu, not an inspection report")
    assert read_report(tmp_path / "menu.pdf") == Reading(LAYOUT_UNREADABLE, [], NO_KNOWN_LAYOUT)


@pytest.mark.usefixtures("files_on_hand")
def test_one_unreadable_report_leaves_the_rest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The other reports still rebuild; the skipped one is listed with its problem."""
    settings = make_settings(tmp_path)
    write_manifest(
        settings,
        [
            {"file": "good.pdf", "sha256": "a", "week_end": "2026-10-31", "seen_at": "2026-11-02"},
            {"file": "week.pdf", "sha256": "b", "week_end": "2026-11-07", "seen_at": "2026-11-09"},
        ],
    )
    good = inspection("Approved", "good.pdf")
    monkeypatch.setattr(
        rebuild_module,
        "parse_report",
        lambda pdf: refuse(pdf) if pdf.name == "week.pdf" else Reading(LAYOUT_CURRENT, [good]),
    )
    rebuilt = rebuild(settings)
    assert [i.report_file for i in rebuilt.inspections] == ["good.pdf"]
    assert [(r.file, r.layout, r.problem) for r in rebuilt.reports] == [
        ("good.pdf", LAYOUT_CURRENT, ""),
        ("week.pdf", LAYOUT_UNREADABLE, LAYOUT_PROBLEM),
    ]


@pytest.mark.usefixtures("files_on_hand")
def test_dated_report_reading_nothing_is_flagged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A dated current-layout report whose summary gave no rows is unreadable (an untagged PDF), not a quiet week."""
    settings = make_settings(tmp_path)
    write_manifest(
        settings,
        [
            {"file": "dated.pdf", "sha256": "a", "week_end": "2026-11-07", "seen_at": "2026-11-09"},
            {"file": "undated.pdf", "sha256": "b", "seen_at": "2025-03-10"},
        ],
    )
    monkeypatch.setattr(rebuild_module, "parse_report", lambda _pdf: Reading(LAYOUT_CURRENT, []))
    assert [(r.file, r.layout, r.problem) for r in rebuild(settings).reports] == [
        ("undated.pdf", LAYOUT_CURRENT, ""),
        ("dated.pdf", LAYOUT_UNREADABLE, EMPTY_SUMMARY),
    ]


def test_real_archive_end_to_end(tmp_path: Path) -> None:
    """Every archived report parses with its layout, and the database answers CLI queries."""
    settings = make_settings(tmp_path)
    pinned = [
        line
        for line in (ARCHIVE / "manifest.jsonl").read_text(encoding="utf-8").splitlines()
        if json.loads(line)["file"] in EXPECTED_REPORT_INSPECTIONS
    ]
    settings.manifest.write_text("\n".join(pinned) + "\n", encoding="utf-8")
    settings = Settings(**{**settings.__dict__, "archive_dir": ARCHIVE})

    rebuilt = rebuild(settings)
    write_database(rebuilt, settings.db, settings.archive_dir)

    assert {r.file: r.inspections for r in rebuilt.reports} == EXPECTED_REPORT_INSPECTIONS
    assert len({(i.inspection_id, i.date) for i in rebuilt.inspections}) == len(rebuilt.inspections)
    store = LocalStore(db_path=settings.db)
    (place,) = store.search_establishments("ALBUQ GRAND SENIOR")
    assert place["has_pest_history"] == 1
    assert store.get_stats()["total_inspections"] == len(rebuilt.inspections)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("Long Cao LLC DBA Dragon Sushi", ("Dragon Sushi", "Long Cao LLC"), id="dba_upper"),
        pytest.param("AN BE LLC dba Saigon Restaurant", ("Saigon Restaurant", "AN BE LLC"), id="dba_lower"),
        pytest.param("Acme Inc d/b/a Taco Spot", ("Taco Spot", "Acme Inc"), id="dba_slashed"),
        pytest.param("BAMBOO", ("BAMBOO", None), id="no_dba"),
        pytest.param("DBA HOLDINGS", ("DBA HOLDINGS", None), id="dba_word_first"),
    ],
)
def test_split_dba(raw: str, expected: tuple[str, str | None]) -> None:
    """The name people know is shown; the legal name is kept separately."""
    assert split_dba(raw) == expected


def test_strip_city() -> None:
    """Feed addresses end with the city, state and ZIP; PDFs don't."""
    assert strip_city("7202 MENAUL BLVD NE ALBUQUERQUE, NM 87110 ") == "7202 MENAUL BLVD NE"
    assert strip_city("6902 MENAUL BLVD NE Albuquerque, NM 87110-1234") == "6902 MENAUL BLVD NE"
    assert strip_city("840 SAN MATEO BLVD SE") == "840 SAN MATEO BLVD SE"


def feed_record(number: str, day: str, status: str = "Approved", violations: int = 2) -> FeedRecord:
    """A status-feed record at the test cafe's address."""
    return FeedRecord(
        number=number,
        date=day,
        kind="Routine Food Establishment Inspection",
        status=status,
        name="TEST CAFE",
        legal_name=None,
        address="100 CENTRAL AVE SW",
        lat=35.08,
        lng=-106.65,
        violations=violations,
        risk="3",
        time="14:20",
    )


def test_merge_feed() -> None:
    """A matching record adds coordinates only; the feed's count, time and unmatched records stay out."""
    detailed = inspection("Approved", "r.pdf")
    records = [feed_record("PT0000001", "2026-10-29", violations=1), feed_record("RT-9", "2026-06-08", "Closure", 28)]
    (enriched,) = merge_feed([detailed], records)
    assert (enriched.lat, enriched.lng, enriched.violation_count, enriched.time) == (35.08, -106.65, None, None)


def test_merge_feed_details_for_audit() -> None:
    """With feed_details (audit only) the count, time and feed-only inspections are added."""
    enriched, feed_only = merge_feed(
        [inspection("Approved", "r.pdf")],
        [feed_record("PT0000001", "2026-10-29", violations=1), feed_record("RT-9", "2026-06-08", "Closure", 28)],
        feed_details=True,
    )
    assert (enriched.violation_count, enriched.time, feed_only.time) == (1, "14:20", "14:20")
    assert (feed_only.inspection_id, feed_only.status, feed_only.violation_count) == ("RT-9", "Closure", 28)
    assert (feed_only.has_details, feed_only.violations, feed_only.report_file) == (False, (), "")


def test_unmatched_inspection_gets_coordinates_by_address() -> None:
    """A follow-up the feed doesn't carry still lands on the map via its address."""
    follow_up = replace(inspection("Approved", "r.pdf"), inspection_id="CAC-1")
    (enriched,) = merge_feed([follow_up], [feed_record("RT-9", "2026-06-08")])
    assert (enriched.lat, enriched.violation_count, enriched.time) == (35.08, None, None)


@pytest.mark.usefixtures("files_on_hand")
def test_amended_status_and_dba_and_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A later report's changed status keeps the first one; DBA names split; `since` drops older inspections."""
    settings = make_settings(tmp_path)
    write_manifest(
        settings,
        [
            {"file": "first.pdf", "sha256": "a", "week_end": "2026-10-31", "seen_at": "2026-11-02"},
            {"file": "amended.pdf", "sha256": "b", "week_end": "2026-10-31", "seen_at": "2026-11-04"},
        ],
    )
    old = replace(inspection("Approved", "first.pdf"), inspection_id="OLD", date="2025-01-02")
    statuses = {"first.pdf": "Approved", "amended.pdf": "Conditional Approved"}

    def parsed(pdf: Path) -> Reading:
        current = replace(inspection(statuses[pdf.name], pdf.name), name="ACME LLC DBA TEST CAFE")
        return Reading(LAYOUT_CURRENT, [current, old])

    monkeypatch.setattr(rebuild_module, "parse_report", parsed)
    (only,) = rebuild(settings, date(2025, 11, 9)).inspections
    assert (only.status, only.amended_from) == ("Conditional Approved", "Approved")
    assert (only.name, only.legal_name) == ("TEST CAFE", "ACME LLC")


def test_permit_line_pages() -> None:
    """Each permit's Operational Status line, by the page (1-based) that first prints it; hyphenated numbers too."""
    text = (
        "Summary Table\nFood Establishment (Permit # - PT0156723) - Operational Status \u2013 Open\n"
        "\fFood Establishment (Permit # - FOODEST-2025-00423) - Operational Status - Closed\n"
        "\fDate: 10/28/2026 - #: PT0156723 - Inspection Result: Approved\n"
    )
    assert permit_line_pages(text) == {"PT0156723": 1, "FOODEST-2025-00423": 2}
