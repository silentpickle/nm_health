# Copyright (c) 2026 nm_health contributors
"""Rhode Island's reader, pinned whole: what it asks for, what it saves and what it reads."""

import gzip
import json
import time
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError

import pytest

from nm_health.agencies import collect
from nm_health.agencies.registry import AGENCIES

AGENCY = AGENCIES["rhode-island"]
SITE = "https://ri.healthinspections.us"
API = f"{SITE}/ri/API/index.cfm"
SINCE = date(2026, 1, 1)
SERVER_ERROR = 500
REPORT = "../_templates/62/Restaurant/_report_full.cfm"
PRINTABLE = (
    f"{REPORT}?inspID=11&domainID=62&userID=0&rtype=Restaurant&reportIDParent=0&dsn=DHD_62"
    "&wguid=1&wgunm=someone&wgdmn=630_2&logintime=now&public=1"
)


def place(number: str, day: str) -> collect.Row:
    """One listed place."""
    columns = {"0": "1 MAIN ST WARWICK RI 02888", "1": f"Last Inspection Date:{day}", "2": "License Type: Food"}
    return {"id": number, "name": "TEST  CAFE", "mapAddress": "1 MAIN ST WARWICK RI 02888", "columns": columns}


def inspection(number: int, facility: str, violations: collect.Row) -> collect.Row:
    """One inspection as the site answers it."""
    columns = {"0": "Inspection Date: 01-02-2026", "1": "Inspection Purpose: Routine", "2": "Food"}
    printable = PRINTABLE if number else ""
    return {
        "inspectionId": number,
        "facilityId": facility,
        "printablePath": printable,
        "columns": columns if number else {"0": "No Inspections To Display"},
        "violations": violations,
    }


CITED = {"0": ["55 - PHYSICAL facilities clean"], "1": ["55 - PHYSICAL facilities clean", "no code here"]}
LIST = {
    f"{API}/facilities/1/0": [place("new=", "03-01-2026"), place("edge", "01-01-2026")],
    f"{API}/facilities/2/0": [place("edge", "01-01-2026"), place("next", "02-01-2026")],
    f"{API}/facilities/3/0": [place("late", "01-05-2026"), place("none", ""), place("old", "12-31-2025")],
}
DETAILS = {
    f"{API}/inspectionsData/late": [inspection(0, "late", {})],
    f"{API}/inspectionsData/edge": [inspection(12, "edge", {})],
    f"{API}/inspectionsData/next": [inspection(13, "next", {})],
    f"{API}/inspectionsData/new%3D": [inspection(11, "new=", CITED)],
}
SAVED = {
    "places-00001.json.gz": LIST[f"{API}/facilities/1/0"],
    "places-00002.json.gz": LIST[f"{API}/facilities/2/0"],
    "places-00003.json.gz": LIST[f"{API}/facilities/3/0"],
    "inspections-late-2026-01-05.json.gz": DETAILS[f"{API}/inspectionsData/late"],
    "inspections-edge-2026-01-01.json.gz": DETAILS[f"{API}/inspectionsData/edge"],
    "inspections-next-2026-02-01.json.gz": DETAILS[f"{API}/inspectionsData/next"],
    "inspections-new=-2026-03-01.json.gz": DETAILS[f"{API}/inspectionsData/new%3D"],
}


def answers(monkeypatch: pytest.MonkeyPatch, replies: Mapping[str, object]) -> list[str]:
    """Answer each address from the table; one that isn't there fails as the server does."""
    asked: list[str] = []

    def download(url: str, *_rest: object) -> bytes:
        asked.append(url)
        if url not in replies:
            raise HTTPError(url, SERVER_ERROR, "broken", Message(), None)
        return json.dumps(replies[url]).encode()

    monkeypatch.setattr(collect, "download", download)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    return asked


def saved(folder: Path) -> dict[str, object]:
    """Every saved file and what it holds."""
    return {path.name: json.loads(gzip.decompress(path.read_bytes())) for path in folder.glob("*.gz")}


def test_fetch_and_read_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A broken first page, a place listed twice, the window's edge, an undated place and a place with none."""
    asked = answers(monkeypatch, {**LIST, **DETAILS})
    saver = collect.start(tmp_path / "agency", "test", 1, 0)
    AGENCY.fetch(saver, SINCE)
    broken = f"{API}/facilities/0/0"
    assert saver.failed == [broken]
    assert list(dict.fromkeys(asked)) == [broken, *LIST, *DETAILS]
    assert saved(saver.folder) == SAVED
    visits = [asdict(visit) for visit in AGENCY.read(saver.folder)]
    link = (
        f"{SITE}/_templates/62/Restaurant/_report_full.cfm?inspID=11&domainID=62&rtype=Restaurant&dsn=DHD_62&public=1"
    )
    common = {
        "name": "TEST CAFE",
        "address": "1 MAIN ST WARWICK",
        "date": "2026-01-02",
        "result": "No overall result given",
        "kind": "Inspection Purpose: Routine".partition(": ")[2],
        "city": "",
        "zip": "02888",
        "lat": None,
        "lng": None,
        "score": "",
        "link": link,
        "findings": (),
    }
    cited = (
        {"text": "Physical facilities clean", "code": "55", "note": "", "serious": False},
        {"text": "", "code": "no code here", "note": "", "serious": False},
    )
    assert sorted(visits, key=lambda visit: visit["id"]) == [
        {**common, "id": "11", "order": "11", "place_id": "new=", "findings": cited},
        {**common, "id": "12", "order": "12", "place_id": "edge"},
        {**common, "id": "13", "order": "13", "place_id": "next"},
    ]


def test_stops_at_an_empty_page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page with no places ends the list."""
    asked = answers(monkeypatch, {f"{API}/facilities/0/0": []})
    AGENCY.fetch(collect.start(tmp_path / "agency", "test", 1, 0), SINCE)
    assert asked == [f"{API}/facilities/0/0"]


def test_second_fetch_asks_only_for_the_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place with the same last day isn't asked about again."""
    replies = {
        f"{API}/facilities/0/0": [place("new", "03-01-2026")],
        f"{API}/facilities/1/0": [],
        f"{API}/inspectionsData/new": [],
    }
    folder = tmp_path / "agency"
    for _ in ("first", "second"):
        asked = answers(monkeypatch, replies)
        saver = collect.start(folder, "test", 1, 0)
        AGENCY.fetch(saver, SINCE)
        collect.finish(saver, folder)
    assert asked == [f"{API}/facilities/0/0", f"{API}/facilities/1/0"]


def test_list_that_is_not_a_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The message names the state and shows the answer."""
    answers(monkeypatch, {f"{API}/facilities/0/0": {"error": "busy"}})
    with pytest.raises(collect.SourceError, match=r"^Rhode Island: not a list: \{'error': 'busy'\}$"):
        AGENCY.fetch(collect.start(tmp_path / "agency", "test", 1, 0), SINCE)
