# Copyright (c) 2026 nm_health contributors
"""Maricopa County: listing permits, reading their pages and reports, and what is never saved."""

import gzip
import json
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from nm_health.agencies import collect, forms, maricopa_county
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.record import Visit
from nm_health.agencies.store import newest_first
from nm_health.statuses import CLOSED, Doors, State, meaning, unlisted

TODAY = date(2026, 3, 30)
SINCE = date(2026, 1, 1)
PERMIT, MOBILE = "FD-00001", "MF-00-0002"
ADDRESS = "1 MAIN ST  PHOENIX AZ 85003"
Line = tuple[str, str, str, str, str, str]
CLEAN: Line = ("3/2/2026", "Food Routine Inspection", "A", "Completed", "0", "INSP-1")
CITED: Line = ("2/3/2026", "Food Routine Inspection", "Not Participating", "Re-inspection required", "1", "INSP-2")
OLD: Line = ("3/4/2025", "Food Routine Inspection", "B", "Completed", "0", "INSP-0")


def _listing(*permits: tuple[str, str]) -> bytes:
    rows = [
        {
            "permitId": permit,
            "permitType": kind,
            "businessName": "TEST CAFE",
            "businessAddressConcat": ADDRESS,
            "notes": "call PAT",
        }
        for permit, kind in permits
    ]
    return json.dumps({"data": rows}, separators=(",", ":")).encode()


def _permit_page(*lines: Line, permit: str = PERMIT, count: int | None = None) -> bytes:
    body = "".join(
        "<tr>"
        + "".join(f"<td> {cell} </td>" for cell in line[:5])
        + f"<td></td><td><a href='/Inspection/{permit}/{line[5]}'><i></i></a></td></tr>"
        for line in lines
    )
    head = "".join(f"<th> {heading} </th>" for heading in (*maricopa_county.HEADINGS, "Cutting Edge", ""))
    total = len(lines) if count is None else count
    return (
        f"<html><body><h1>Inspections for {permit}</h1><p>{total} Inspections Retrieved</p>"
        f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"
        "<table><thead><tr><th>Violation Category</th></tr></thead><tbody><tr><td>Priority</td></tr></tbody></table>"
        "</body></html>"
    ).encode()


def _violations(*numbers: str) -> str:
    return "".join(
        f"<p><span class='fw-bold'>Violation #:</span> {number}</p>"
        "<p><span class='fw-bold'>Description:</span> Proper Cold Holding Temperatures </p>"
        "<p class='commentBlock'><span class='fw-bold'>Comments:</span></p>\n"
        "<p class='mb-1'>PRIORITY VIOLATION-3-501.16 - Priority: Cold Holding. </p><p class='mb-1'>Milk at 50F.</p>"
        for number in numbers
    )


SIGNED = "Signer: Pat Doe, 602-555-0100"


def _report_page(line: Line, violations: str, permit: str = PERMIT, said: str = SIGNED) -> bytes:
    fields = {"Business Name": "TEST CAFE", "Permit Number": permit, "Inspection Purpose": line[1]}
    fields["Inspection Date"] = line[0]
    body = "".join(
        f"<div><span class='fw-bold'>{label}</span><br /><span>{value}</span></div>" for label, value in fields.items()
    )
    comments = f"<h2>Comments/Details</h2><div id='linkify'><br>{said}</div>"
    return f"<html><body>{body}<div id='Violations'>{violations}</div>{comments}</body></html>".encode()


@pytest.fixture
def saver(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> collect.Saver:
    """A saver into an empty folder, on a known day, with a small county."""
    monkeypatch.setattr(maricopa_county, "today_utc", lambda: datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC))
    monkeypatch.setattr(maricopa_county, "ZIPS", range(85003, 85005))
    monkeypatch.setattr(maricopa_county, "NAME_PARTS", "a")
    monkeypatch.setattr(maricopa_county, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    return collect.start(tmp_path / "agency", "archiver/1", 1, 0)


def _site(monkeypatch: pytest.MonkeyPatch, answer: Callable[[str], bytes]) -> list[str]:
    """Answer each request with answer(what was asked); returns what was asked."""
    asked: list[str] = []

    def send(_session: forms.Session[Page], url: str, form: bytes | None) -> Page:
        what = url.removeprefix(maricopa_county.SITE)
        if form is not None:
            fields = parse_qs(form.decode())
            what = next(f"{name}={values[0]}" for name, values in fields.items() if name != "draw")
        asked.append(what)
        return Page(url, answer(what))

    monkeypatch.setattr(forms.Session, "_send", send)
    return asked


def _county(*lines: Line, violations: str = "", count: int | None = None, said: str = SIGNED) -> Callable[[str], bytes]:
    def answer(what: str) -> bytes:
        if what == "licenseSearchParams[Zip]=85003":
            return _listing((PERMIT, "Food Establishment - Eating & Drinking"), ("SP-1", "Swimming Pool"))
        if what.startswith("licenseSearch"):
            return _listing()
        if what.startswith("/Permit/"):
            return _permit_page(*lines, count=count)
        line = next(line for line in lines if what.endswith(line[5]))
        return _report_page(line, violations, said=said)

    return answer


def _visits(saver: collect.Saver) -> list[Visit]:
    maricopa_county.fetch(saver, SINCE)
    return list(maricopa_county.read(saver.folder))


def _saved(saver: collect.Saver) -> str:
    return " ".join(gzip.decompress(path.read_bytes()).decode() for path in saver.folder.glob("*.gz"))


def test_clean_inspection_needs_no_report(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An A with no priority violation is read from the permit's page alone; old ones and pools are left out."""
    asked = _site(monkeypatch, _county(CLEAN, OLD))
    [visit] = _visits(saver)
    assert (visit.id, visit.result, visit.date, visit.findings) == (f"{PERMIT}-INSP-1", "A", "2026-03-02", ())
    assert (visit.address, visit.zip) == ("1 MAIN ST PHOENIX", "85003")
    assert visit.link == f"{maricopa_county.SITE}/Inspection/{PERMIT}/INSP-1"
    assert [what for what in asked if what.startswith("/")] == [f"/Permit/PermitResults/{PERMIT}"]
    assert asked[:3] == [
        "licenseSearchParams[Zip]=85003",
        "licenseSearchParams[Zip]=85004",
        "licenseSearchParams[BusinessName]=a",
    ]


def test_violations_read_without_private_fields(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report gives each violation and its notes; general comments and the list's notes are never saved."""
    _site(monkeypatch, _county(CITED, violations=_violations("22", "33")))
    [visit] = _visits(saver)
    assert visit.result == "Re-inspection required"
    assert [finding.code for finding in visit.findings] == ["22", "33"]
    first = visit.findings[0]
    assert first.text == "Proper Cold Holding Temperatures"
    assert first.note == "PRIORITY VIOLATION-3-501.16 - Priority: Cold Holding. Milk at 50F."
    assert first.serious
    for private in ("Pat Doe", "602-555", "call PAT", "Signer"):
        assert private not in _saved(saver)


def _report_saved(saver: collect.Saver) -> list[dict[str, object]]:
    [path] = saver.folder.glob("report-*.gz")
    return list(json.loads(gzip.decompress(path.read_bytes())))


def test_routine_comment_is_not_kept(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sentence nearly every report carries says nothing, and the report is saved as read and silent."""
    said = "Predefined Comment: No County legal action will result from this inspection.<br>Signer: Pat Doe"
    _site(monkeypatch, _county(CITED, violations=_violations("22"), said=said))
    [visit] = _visits(saver)
    assert [finding.code for finding in visit.findings] == ["22"]
    assert _report_saved(saver)[0]["Said"] == []


def test_suspension_sentence_kept_alone(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sentence about a suspension is quoted; the name beside it is not saved, nor a phone inside it."""
    said = "Spoke with Pat Doe.The permit is suspended, call 602-555-0100. Legal action may follow.<br>Signer: Pat Doe"
    _site(monkeypatch, _county(CITED, violations=_violations("22"), said=said))
    [visit] = _visits(saver)
    quoted = [finding.note for finding in visit.findings if finding.text == maricopa_county.SAID_TITLE]
    assert len(quoted) == 2
    assert quoted[0].startswith("The permit is suspended, call ")
    assert quoted[1] == "Legal action may follow."
    assert visit.result == "Re-inspection required"
    for private in ("Pat Doe", "602-555"):
        assert private not in _saved(saver)


def test_name_of_manager_is_never_saved(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A person named after their job is dropped from a violation's note and from the comments on closing."""
    met = "Permit suspended: talked with the manager, Pat. Sewage on the floor."
    noted = _violations("1").replace("Milk at 50F.", met)
    _site(monkeypatch, _county(CITED, violations=noted, said=met))
    [visit] = _visits(saver)
    assert "Pat" not in _saved(saver)
    assert [finding.note for finding in visit.findings] == [
        "PRIORITY VIOLATION-3-501.16 - Priority: Cold Holding. " + met.replace(", Pat", ""),
        "Permit suspended: talked with the manager.",
    ]


def test_training_is_no_inspection(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A class for the staff doesn't hide the grade of the inspection before it."""
    training: Line = ("3/9/2026", maricopa_county.TRAINING, "", "Completed", "0", "INSP-3")
    _site(monkeypatch, _county(CLEAN, training))
    assert [visit.kind for visit in _visits(saver)] == [CLEAN[1]]


def test_silent_report_with_nothing_cited(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report with no violations and nothing said is still saved as read."""
    line: Line = ("3/9/2026", "Re-Inspection", "R", "Re-Inspection Completed", "0", "INSP-3")
    _site(monkeypatch, _county(line, said=""))
    [visit] = _visits(saver)
    assert visit.findings == ()
    assert _report_saved(saver) == [{"Key": f"{PERMIT}-INSP-3", "Cited": [], "Said": []}]


def test_stopped_fetch_asks_nothing_twice(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """What was saved is used again; a permit's page is asked again after its days are up."""
    _site(monkeypatch, _county(CITED, violations=_violations("22")))
    maricopa_county.fetch(saver, SINCE)
    folder = saver.folder.with_name("agency")
    collect.finish(saver, folder)
    asked = _site(monkeypatch, _county(CITED, violations=_violations("22")))
    again = collect.start(folder, "archiver/1", 1, 0)
    assert len(_visits(again)) == 1
    assert asked == []
    later = TODAY + timedelta(days=maricopa_county.PERMIT_DAYS)
    monkeypatch.setattr(maricopa_county, "today_utc", lambda: datetime(later.year, later.month, later.day, tzinfo=UTC))
    maricopa_county.fetch(collect.start(folder, "archiver/1", 1, 0), SINCE)
    assert f"/Permit/PermitResults/{PERMIT}" in asked
    assert not any(what.startswith("/Inspection/") for what in asked)


def test_no_permit_anywhere_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A zip with nothing is normal; nothing at all is not."""
    _site(monkeypatch, lambda _what: _listing())
    with pytest.raises(SourceError, match="no search found"):
        maricopa_county.fetch(saver, SINCE)


def test_place_with_no_inspections(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A permit whose page lists none gives no visit."""
    _site(monkeypatch, _county())
    assert _visits(saver) == []


def test_count_that_differs_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A table shorter than the page's own count stops the fetch."""
    _site(monkeypatch, _county(CLEAN, count=2))
    with pytest.raises(SourceError, match="got 1 rows and the site says 2"):
        maricopa_county.fetch(saver, SINCE)


def test_list_at_a_limit_stops(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A search answering a round number of permits looks cut off."""
    monkeypatch.setattr(maricopa_county, "ROUND_LIMIT", 2)
    _site(monkeypatch, _county(CLEAN))
    with pytest.raises(SourceError, match="look cut off"):
        maricopa_county.fetch(saver, SINCE)


@pytest.mark.parametrize("wrong", ["permit", "report"])
def test_wrong_page_is_refused(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch, wrong: str) -> None:
    """A page for another permit or inspection is asked for again, then stops the fetch."""
    county = _county(CITED, violations=_violations("22"))

    def answer(what: str) -> bytes:
        if wrong == "permit" and what.startswith("/Permit/"):
            return _permit_page(CITED, permit=MOBILE)
        if wrong == "report" and what.startswith("/Inspection/"):
            return _report_page(CLEAN, "")
        return county(what)

    _site(monkeypatch, answer)
    with pytest.raises(WrongPageError, match="was shown"):
        maricopa_county.fetch(saver, SINCE)


def test_missing_violations_show_their_count(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen live: a report counts a priority violation and describes none. It is never shown as clean."""
    _site(monkeypatch, _county(CITED))
    [visit] = _visits(saver)
    assert [finding.serious for finding in visit.findings] == [True]
    assert "doesn't describe" in visit.findings[0].text
    assert saver.failed == []


def test_missing_violations_asked_again_later(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stopped fetch doesn't ask again; one a month later does, as the county may have filled it in."""
    report = f"/Inspection/{PERMIT}/{CITED[-1]}"
    asked = _site(monkeypatch, _county(CITED))
    maricopa_county.fetch(saver, SINCE)
    later = replace(saver, earlier=(saver.folder,), files=[])
    asked.clear()
    maricopa_county.fetch(later, SINCE)
    assert report not in asked
    month_on = datetime(TODAY.year, TODAY.month, TODAY.day, tzinfo=UTC) + timedelta(days=maricopa_county.PERMIT_DAYS)
    monkeypatch.setattr(maricopa_county, "today_utc", lambda: month_on)
    maricopa_county.fetch(later, SINCE)
    assert report in asked


@pytest.mark.parametrize(("described", "stops"), [(99, True), (594, False)], ids=["over_share", "at_share"])
def test_many_missing_violations_stop(saver: collect.Saver, described: int, *, stops: bool) -> None:
    """Six reports that describe nothing are too many of 105, and few enough of 600."""
    names = [f"report-{n}.json.gz" for n in range(described)]
    names += [f"report-{n}-{maricopa_county.SILENT}-1.json.gz" for n in range(collect.MOST_FAILED + 1)]
    saver.files += [{"file": name} for name in names]
    expected = pytest.raises(SourceError, match="page changed") if stops else nullcontext()
    with expected:
        maricopa_county._expect_few_silent(saver)  # noqa: SLF001


def test_corrected_count_not_described(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A completed re-inspection that counts priority violations and lists none isn't shown as clean."""
    counted: Line = ("3/9/2026", "Re-Inspection", "R", "Re-Inspection Completed", "3", "INSP-3")
    _site(monkeypatch, _county(counted))
    [visit] = _visits(saver)
    assert [(finding.text, finding.serious) for finding in visit.findings] == [
        (forms.UNDESCRIBED.format("Priority", "3"), True)
    ]


def _broken(*lines: Line) -> Callable[[str], bytes]:
    """A county whose report pages load without the report, as its site sometimes answers."""
    county = _county(*lines)
    gone = f"<p>{maricopa_county.UNAVAILABLE}</p><p>Please try again later.</p></body>".encode()

    def answer(what: str) -> bytes:
        page = county(what)
        return page.partition(b"<div id='Violations'>")[0] + gone if what.startswith("/Inspection/") else page

    return answer


def test_unavailable_report_shows_its_count(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The inspection keeps its grade and count, the address is listed as failed, and the next fetch asks again."""
    graded: Line = ("3/9/2026", "Food Routine Inspection", "D", "Re-inspection required", "3", "INSP-3")
    asked = _site(monkeypatch, _broken(graded))
    [visit] = _visits(saver)
    assert visit.result == "D"
    assert [(finding.text, finding.serious) for finding in visit.findings] == [
        (forms.UNDESCRIBED.format("Priority", "3"), True)
    ]
    assert saver.failed == [visit.link]
    asked.clear()
    maricopa_county.fetch(saver, SINCE)
    assert f"/Inspection/{PERMIT}/INSP-3" in asked


def test_many_unavailable_reports_stop(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """When the county can't show more than a few, it is an outage and the fetch stops."""
    lines = [
        ("3/9/2026", "Food Routine Inspection", "D", "Re-inspection required", "3", f"INSP-{number}")
        for number in range(collect.MOST_FAILED + 1)
    ]
    _site(monkeypatch, _broken(*lines))
    with pytest.raises(SourceError, match="reports the site won't give"):
        maricopa_county.fetch(saver, SINCE)


ROUTINE_DONE: Line = ("2/3/2026", "Mobile Food Routine Inspection", "Not Participating", "Completed", "0", "INSP-5")
GRADED: Line = ("2/3/2026", "Food Routine Inspection", "B", "Completed", "0", "INSP-6")
CORRECTED: Line = ("2/3/2026", "Re-Inspection", "R", "Re-Inspection Completed", "0", "INSP-1")
STILL_OWED: Line = ("2/3/2026", "Re-Inspection", "R", "Re-inspection required", "0", "INSP-9")


@pytest.mark.parametrize(
    ("same_day", "latest"),
    [
        ((CITED, SIGNED), maricopa_county.SUSPENSION),
        ((ROUTINE_DONE, SIGNED), maricopa_county.SUSPENSION),
        ((STILL_OWED, "Call the office to lift suspension."), maricopa_county.SUSPENSION),
        ((STILL_OWED, "Suspension has been lifted."), maricopa_county.OPEN_AND_OWED),
        ((ROUTINE_DONE, "Facilities Inspection; Suspension lifted"), maricopa_county.OPEN_AGAIN),
        ((CORRECTED, "Suspension has meen lifted."), maricopa_county.OPEN_AGAIN),
        ((ROUTINE_DONE, "Lifting Immediate Suspension"), maricopa_county.OPEN_AGAIN),
        ((ROUTINE_DONE, "Suspension has not lifted."), maricopa_county.SUSPENSION),
        ((GRADED, "Suspension lifted."), "B"),
        ((CORRECTED, SIGNED), "Re-Inspection Completed"),
    ],
    ids=[
        "what_led_to_it",
        "says_nothing",
        "not_lifted_yet",
        "lifted_with_fixes_owed",
        "lifted",
        "lifted_misspelled",
        "lifting_now",
        "said_not_lifted",
        "lifted_and_graded",
        "corrected",
    ],
)
@pytest.mark.parametrize("listed_first", [True, False], ids=["other_listed_first", "suspension_listed_first"])
def test_suspension_closes_until_lifted(
    saver: collect.Saver,
    monkeypatch: pytest.MonkeyPatch,
    same_day: tuple[Line, str],
    latest: str,
    *,
    listed_first: bool,
) -> None:
    """A suspended permit is closed that day unless an inspection the same day lifted it, whichever is listed first."""
    other, said = same_day
    suspended: Line = ("2/3/2026", maricopa_county.SUSPENSION, "", "Completed", "0", "INSP-4")
    lines = (other, suspended) if listed_first else (suspended, other)
    _site(monkeypatch, _county(*lines, violations=_violations("6"), said=said))
    visits = newest_first(maricopa_county.AGENCY, _visits(saver))
    assert visits[0].result == latest
    [closing] = [visit for visit in visits if visit.kind == maricopa_county.SUSPENSION]
    assert meaning(maricopa_county.STATUSES, closing.result) == CLOSED
    assert [finding.serious for finding in closing.findings if finding.code] == [True]


@pytest.mark.parametrize("result", [maricopa_county.OPEN_AGAIN, maricopa_county.OPEN_AND_OWED])
def test_lifted_suspension_opens_doors(result: str) -> None:
    """Both results that say a suspension was lifted let the place open, and neither is a pass."""
    means = meaning(maricopa_county.STATUSES, result)
    assert means.doors is Doors.OPEN
    assert means.state is not State.GOOD


def test_suspension_reason_always_serious(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """What a permit is suspended for is serious, though the county marks it no priority violation."""
    suspended: Line = ("2/3/2026", maricopa_county.SUSPENSION, "", "Completed", "0", "INSP-4")
    unmarked = _violations("3").replace(maricopa_county.PRIORITY_MARK, "8-404.11 - Priority")
    _site(monkeypatch, _county(suspended, violations=unmarked))
    [visit] = _visits(saver)
    assert [(finding.code, finding.serious) for finding in visit.findings] == [("3", True)]


def _read_row(saver: collect.Saver, grade: str, status: str, address: str = ADDRESS) -> Visit:
    """What `read` makes of one saved inspection."""
    place = {"permitId": PERMIT, "businessName": "TEST CAFE", "businessAddressConcat": address}
    row = {"Permit": PERMIT, "Id": "INSP-1", "On": "3/2/2026", "Grade": grade, "Status": status}
    saver.keep(json.dumps([place]).encode(), "places-1.json", "")
    saver.keep(json.dumps([row]).encode(), "permit-1.json", "")
    [visit] = maricopa_county.read(saver.folder)
    return visit


@pytest.mark.parametrize(
    ("grade", "status", "result"),
    [
        ("D", "Re-inspection required", "D"),
        ("Cutting Edge A+", "Completed", "Cutting Edge A+"),
        ("R", "Re-Inspection Completed", "Re-Inspection Completed"),
        ("", "Completed", maricopa_county.NO_RESULT),
        ("R", "Completed", maricopa_county.NO_RESULT),
        ("Not Participating", "Completed", "Not Participating"),
        ("Not Participating", "Re-Inspection Required", "Re-Inspection Required"),
    ],
)
def test_result_words(saver: collect.Saver, grade: str, status: str, result: str) -> None:
    """The grade where there is one, else the status; each is a word the table lists."""
    assert _read_row(saver, grade, status).result == result
    assert not unlisted(maricopa_county.STATUSES, [result])


def test_unknown_status_is_passed_on(saver: collect.Saver) -> None:
    """A status never seen is left for the load to count."""
    assert _read_row(saver, "A", "Suspended").result == "Suspended"


@pytest.mark.parametrize(
    ("printed", "address", "zip_code"),
    [
        ("    Phoenix AZ ", "Phoenix", ""),
        ("     AZ ", "", ""),
        ("2 A ST MESA AZ 852011234", "2 A ST MESA", "85201"),
    ],
)
def test_address_as_printed(saver: collect.Saver, printed: str, address: str, zip_code: str) -> None:
    """Mobile permits can print a town, or nothing, before the state and no zip."""
    visit = _read_row(saver, "A", "Completed", printed)
    assert (visit.address, visit.zip) == (address, zip_code)
