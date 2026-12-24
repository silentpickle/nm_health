# Copyright (c) 2026 nm_health contributors
"""Montgomery County, Pennsylvania, on the app Rhode Island also uses."""

import gzip
import json
import time
from datetime import date
from pathlib import Path

import pytest

from nm_health.agencies import collect, forms, tyler_portal
from nm_health.agencies.record import Finding
from nm_health.agencies.registry import AGENCIES as REGISTERED
from nm_health.agencies.tyler_portal import MONTGOMERY

SINCE = date(2026, 1, 1)
LIST = f"{MONTGOMERY.api}/facilities/"
DETAIL = f"{MONTGOMERY.api}/inspectionsData/"
AGENCY = tyler_portal.AGENCIES[1]
PRINTABLE = (
    "../_templates/629/inspection/_report_full.cfm?inspectionID=7&parentTableName=tblInspection&dsn=DHD_629"
    "&domainid=629&wguid=1&wgunm=someone&wgdmn=629&logintime=now&public=1"
)
STRIPPED = "inspectionID=7&parentTableName=tblInspection&dsn=DHD_629&domainid=629&public=1"
RULE = "47 - food & non-food contact surfaces cleanable"
WRITTEN = [RULE, "Comments: Cracked board. Call 610-555-0100 or cook@example.com.\r\nAccompanied by EHS Nobody."]


def place(number: str, day: str, address: str = "1 MAIN ST \r\nAMBLER, PA 19002 ") -> collect.Row:
    """One listed place."""
    columns = {"0": address, "1": f"Last Inspection Date: {day}"}
    return {"id": number, "name": "TEST CAFE", "mapAddress": address, "columns": columns}


def inspection(facility: str, violations: collect.Row, number: int = 7) -> collect.Row:
    """One inspection as the site answers it."""
    said = "Comments: EHS Nobody met the owner, 610-555-0100."
    return {
        "inspectionId": number,
        "facilityId": facility,
        "printablePath": PRINTABLE if number else "",
        "columns": {"0": "Inspection Date: 01-02-2026", "1": said},
        "violations": violations,
    }


def serve(monkeypatch: pytest.MonkeyPatch, pages: list[list[collect.Row]], details: dict[str, object]) -> list[str]:
    """Answer the list pages in order and each place's inspections; returns the addresses asked for."""
    asked: list[str] = []
    replies: dict[str, object] = {f"{LIST}{number}": page for number, page in enumerate(pages)}
    replies.update({f"{DETAIL}{number}": rows for number, rows in details.items()})

    def download(url: str, *_rest: object) -> bytes:
        asked.append(url)
        return json.dumps(replies[url]).encode()

    def send(session: forms.Session[forms.Page], url: str, _form: bytes | None) -> forms.Page:
        return session.shown(url, download(url))

    monkeypatch.setattr(collect, "download", download)
    monkeypatch.setattr(forms.Session, "_send", send)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    return asked


def fetched(tmp_path: Path) -> collect.Saver:
    """Fetch into an empty folder."""
    saver = collect.start(tmp_path / "agency", "test", 1, 0)
    AGENCY.fetch(saver, SINCE)
    return saver


def on_disk(folder: Path) -> str:
    """All that was saved."""
    return "".join(gzip.decompress(path.read_bytes()).decode() for path in folder.glob("*.gz"))


def test_two_counties_listed() -> None:
    """Rhode Island keeps its id; the county's is new."""
    assert [agency.id for agency in tyler_portal.AGENCIES] == ["rhode-island", "montgomery-county-pa"]
    assert REGISTERED["rhode-island"] is tyler_portal.AGENCIES[0]


def test_several_pages_and_violations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list's addresses have no trailing 0, and each violation keeps the inspector's note."""
    pages = [[place("a", "01-02-2026")], [place("b", "01-01-2026")], []]
    asked = serve(monkeypatch, pages, {"a": [inspection("a", {"0": WRITTEN})], "b": [inspection("b", {})]})
    saver = fetched(tmp_path)
    assert asked == [f"{LIST}0", f"{LIST}1", f"{LIST}2", f"{DETAIL}b", f"{DETAIL}a"]
    visits = {visit.place_id: visit for visit in AGENCY.read(saver.folder)}
    cited = visits["a"]
    assert (cited.address, cited.city, cited.zip) == ("1 MAIN ST", "AMBLER", "19002")
    assert (cited.id, cited.date, cited.kind, cited.result) == ("7", "2026-01-02", "", "No overall result given")
    assert cited.link == f"{MONTGOMERY.site}/_templates/629/inspection/_report_full.cfm?{STRIPPED}"
    note = "Cracked board. Call [phone removed] or [email removed]."
    assert cited.findings == (Finding("Food & non-food contact surfaces cleanable", "47", note),)
    assert visits["b"].findings == ()


def test_private_fields_are_not_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Overall comments, staff names, phones, emails and sign-in details never reach the disk."""
    serve(monkeypatch, [[place("a", "01-02-2026")], []], {"a": [inspection("a", {"0": WRITTEN})]})
    kept = on_disk(fetched(tmp_path).folder)
    for private in ("Nobody", "555", "example.com", "wguid", "wgunm", "wgdmn", "logintime"):
        assert private not in kept


def test_place_with_no_inspections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The row numbered 0 is not an inspection."""
    serve(monkeypatch, [[place("a", "01-02-2026")], []], {"a": [inspection("a", {}, number=0)]})
    assert not list(AGENCY.read(fetched(tmp_path).folder))


def test_nothing_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An empty list asks about no place."""
    asked = serve(monkeypatch, [[]], {})
    assert not list(AGENCY.read(fetched(tmp_path).folder))
    assert asked == [f"{LIST}0"]


def test_stopped_fetch_does_not_ask_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place saved by an earlier fetch is read from it."""
    pages = [[place("a", "01-02-2026")], []]
    serve(monkeypatch, pages, {"a": [inspection("a", {})]})
    fetched(tmp_path)
    asked = serve(monkeypatch, pages, {})
    fetched(tmp_path)
    assert asked == [f"{LIST}0", f"{LIST}1"]


def test_another_places_inspections(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An answer for another place is asked for again and then stops the fetch."""
    monkeypatch.setattr(collect, "RETRY_WAITS", (0,))
    asked = serve(monkeypatch, [[place("a", "01-02-2026")], []], {"a": [inspection("z", {})]})
    with pytest.raises(forms.WrongPageError, match="asked for place a"):
        fetched(tmp_path)
    assert asked.count(f"{DETAIL}a") == len(("first", "again"))


def test_error_page_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An answer that isn't a list is not read."""
    serve(monkeypatch, [[place("a", "01-02-2026")], []], {"a": {"error": "busy"}})
    with pytest.raises(collect.SourceError, match="Montgomery County, Pennsylvania: not a list"):
        fetched(tmp_path)


@pytest.mark.parametrize("items", [["Comments: alone"], [RULE, "55 - another rule"]])
def test_violation_of_another_shape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, items: list[str]) -> None:
    """A violation that isn't a rule and its comments stops the load."""
    serve(monkeypatch, [[place("a", "01-02-2026")], []], {"a": [inspection("a", {"0": items})]})
    folder = fetched(tmp_path).folder
    with pytest.raises(collect.SourceError, match="not a rule and its comments"):
        list(AGENCY.read(folder))


@pytest.mark.parametrize(
    ("printed", "parts"),
    [
        ("9 A ST STE 2 \r\nKING OF PRUSSIA, PA 19406 ", ("9 A ST STE 2", "KING OF PRUSSIA", "19406")),
        ("9 A ST \r\nCHERRY HILL, NJ 08002", ("9 A ST", "CHERRY HILL, NJ", "08002")),
        ("MOBILE UNIT", ("MOBILE UNIT", "", "")),
        ("", ("", "", "")),
    ],
)
def test_address_lines(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, printed: str, parts: tuple[str, ...]) -> None:
    """The line break divides the street from the town."""
    serve(monkeypatch, [[place("a", "01-02-2026", printed)], []], {"a": [inspection("a", {})]})
    [visit] = AGENCY.read(fetched(tmp_path).folder)
    assert (visit.address, visit.city, visit.zip) == parts
