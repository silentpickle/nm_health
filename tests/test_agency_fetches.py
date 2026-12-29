# Copyright (c) 2026 nm_health contributors
"""Fetching from the sources that answer a little at a time: when to stop, and what not to ask for."""

import json
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError

import pytest

from nm_health.agencies import collect, florida, michigan_counties
from nm_health.agencies.hedgehog import Portal
from nm_health.agencies.tyler_portal import PAUSE_SECONDS, RHODE_ISLAND

SINCE = date(2026, 1, 1)
BEFORE, AFTER = "2025-12-31", "2026-03-01"
PORTAL = Portal("https://example.test", "food", "No rating")


@pytest.fixture
def saver(tmp_path: Path) -> collect.Saver:
    """A saver into an empty folder."""
    return collect.start(tmp_path / "agency", "test", 1, 0)


def answers(monkeypatch: pytest.MonkeyPatch, reply: Callable[[str], object]) -> list[str]:
    """Answer every download with reply(url) as JSON; returns the addresses asked for."""
    asked: list[str] = []

    def download(url: str, *_rest: object) -> bytes:
        asked.append(url)
        return json.dumps(reply(url)).encode()

    monkeypatch.setattr(collect, "download", download)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    return asked


def _inspection(name: str, day: str, *, cited: bool | None, counts: tuple[int | None, int | None]) -> collect.Row:
    minor = {"criticalInfractionCount": counts[0], "nonCriticalInfractionCount": counts[1]}
    return {"id": name, "inspectionDate": day, "hasInfractions": cited, **minor}


def test_rhode_island_stops_at_first_old_place(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list is newest first, so a place last inspected before the window ends it and isn't asked about."""
    pages = [[("new", "01-02-2026"), ("edge", "01-01-2026")], [("new", "01-02-2026"), ("old", "12-31-2025")]]

    def reply(url: str) -> object:
        if "/facilities/" not in url:
            return []
        page = pages[int(url.split("/")[-2])]
        return [{"id": name, "columns": {"1": f"Last Inspection Date:{day}"}} for name, day in page]

    asked = answers(monkeypatch, reply)
    RHODE_ISLAND.fetch(saver, SINCE)
    assert [url.rpartition("/")[2] for url in asked if "inspectionsData" in url] == ["new", "edge"]
    assert len([url for url in asked if "/facilities/" in url]) == len(pages)


def test_rhode_island_goes_past_broken_page(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page the state's server fails on doesn't end the list."""
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))
    server_error = 500

    def reply(url: str) -> object:
        if url.endswith("/facilities/0/0"):
            raise HTTPError(url, server_error, "broken", Message(), None)
        listed = [{"id": "kept", "columns": {"1": "Last Inspection Date:01-02-2026"}}]
        return listed if url.endswith("/facilities/1/0") else []

    asked = answers(monkeypatch, reply)
    RHODE_ISLAND.fetch(saver, SINCE)
    assert asked[-1].endswith("/inspectionsData/kept")
    assert saver.failed == [f"{RHODE_ISLAND.api}/facilities/0/0"]


def test_hedgehog_asks_only_for_findings(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """Old places, old inspections and clean inspections are not asked about; an unsure one is."""
    history = [
        _inspection("cited", AFTER, cited=True, counts=(None, None)),
        _inspection("clean", AFTER, cited=False, counts=(None, None)),
        _inspection("counted", AFTER, cited=None, counts=(0, 1)),
        _inspection("counted-clean", AFTER, cited=None, counts=(0, 0)),
        _inspection("unsure", AFTER, cited=None, counts=(None, None)),
        _inspection("old", BEFORE, cited=True, counts=(1, 0)),
    ]
    listed = [{"id": name, "lastInspectionDate": day} for name, day in (("a", AFTER), ("b", BEFORE), ("c", None))]

    def reply(url: str) -> object:
        if url.endswith("/facilities"):
            return {"result": listed}
        return history if "inspectionDetails" in url else []

    asked = answers(monkeypatch, reply)
    PORTAL.fetch(saver, SINCE)
    assert [url for url in asked if "/facility/" in url] == [f"{PORTAL.api}/food/facility/a/inspectionDetails/"]
    results = [url.rpartition("/")[2] for url in asked if "inspectionResults" in url]
    assert results == ["cited", "counted", "unsure"]


def _michigan_pages(monkeypatch: pytest.MonkeyPatch, pages: list[list[str]]) -> list[str]:
    """Answer one day's lists with these pages of inspection numbers, in the order asked; returns what was asked."""
    monkeypatch.setattr(michigan_counties, "today_utc", lambda: datetime(2026, 1, 15, tzinfo=UTC))
    left = iter(pages)
    return answers(monkeypatch, lambda url: [] if "get_details" in url else [{"HeaderID": n} for n in next(left)])


FULL_PAGE = [f"{n:02d}" for n in range(michigan_counties.PAGE)]


def test_michigan_asks_day_by_day(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A longer range drops all but one of a place's inspections, so each day is asked for by itself."""
    asked = _michigan_pages(monkeypatch, [["a"], FULL_PAGE, ["b"]])
    michigan_counties.County(1).fetch(saver, date(2026, 1, 14))
    lists = [url.partition("from_date=")[2] for url in asked if "get_locations" in url]
    assert lists == [
        "01%2F14%2F2026&to_date=01%2F14%2F2026&partial=on&page=0&type=sword",
        "01%2F15%2F2026&to_date=01%2F15%2F2026&partial=on&page=0&type=sword",
        "01%2F15%2F2026&to_date=01%2F15%2F2026&partial=on&page=1&type=sword",
    ]
    assert len(asked) == len(lists) + len(["a", *FULL_PAGE, "b"])


def test_michigan_rereads_repeated_rows(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A row listed twice means another was dropped, so the day is read again until it turns up."""
    asked = _michigan_pages(monkeypatch, [FULL_PAGE, ["00"], FULL_PAGE, ["dropped"]])
    michigan_counties.County(1).fetch(saver, date(2026, 1, 15))
    assert sum("header_id=dropped" in url for url in asked) == 1


def test_michigan_gives_up_on_a_day(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """A day whose pages never agree stops the fetch rather than losing an inspection quietly."""
    _michigan_pages(monkeypatch, [FULL_PAGE, ["00"]] * michigan_counties.READINGS)
    with pytest.raises(collect.SourceError, match="2026-01-15 never agreed"):
        michigan_counties.County(1).fetch(saver, date(2026, 1, 15))


def test_michigan_tells_unlicensed_places_apart(tmp_path: Path) -> None:
    """A stand-in license doesn't join two places; a real one holds through a new name; trial entries are left out."""
    listed = [
        ("PENDING", "Cafe A", "1 Elm St"),
        ("PENDING", "Cafe B", "2 Oak St"),
        ("", "Cafe C", "3 Ash St"),
        ("100", "Old Name", "4 Fir St"),
        ("100", "New Name", "4 Fir St"),
        ("123", "TEST", "5 Bay St"),
    ]
    saver = collect.Saver(tmp_path, "test", 1, 0)
    rows = [
        {"HeaderID": str(n), "License": license_number, "Name": name, "Address": address, "IsDeleted": "0"}
        for n, (license_number, name, address) in enumerate(listed)
    ]
    saver.keep(json.dumps(rows).encode(), "listed-2026-01-15-0-0000.json", "")
    for row in rows:
        saver.keep(b"[]", f"details-{row['HeaderID']}.json", "")
    places = [visit.place_id for visit in michigan_counties.AGENCIES[0].read(tmp_path)]
    assert places == ["cafe-a-1-elm-st", "cafe-b-2-oak-st", "cafe-c-3-ash-st", "100", "100"]


def test_error_page_is_not_a_list(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """An answer that isn't a list stops the fetch, so nothing half-read is loaded."""
    answers(monkeypatch, lambda _: {"error": "busy"})
    with pytest.raises(collect.SourceError, match="Rhode Island: not a list"):
        RHODE_ISLAND.fetch(saver, SINCE)
    with pytest.raises(collect.SourceError, match="Sword Solutions: not a list"):
        michigan_counties.County(1).fetch(saver, SINCE)


@pytest.mark.parametrize(
    ("printed", "street", "city", "zip_code"),
    [
        ("204 Boise St, Middleton ID 83644", "204 Boise St", "Middleton", "83644"),
        ("1 A St, Ste 2, GREEN VALLEY AZ 85614", "1 A St, Ste 2", "Green Valley", "85614"),
        ("230 Main St, Grandview ID 83624-0000", "230 Main St", "Grandview", "83624-0000"),
        ("230 Main St", "230 Main St", "", ""),
        ("1 A St, Upstairs", "1 A St, Upstairs", "", ""),
        ("", "", "", ""),
    ],
)
def test_portal_address_split(tmp_path: Path, printed: str, street: str, city: str, zip_code: str) -> None:
    """A full address gives its city and zip; a street alone is kept as printed."""
    place = {"id": "p", "lastInspectionDate": AFTER, "siteAddress": printed}
    folder = tmp_path / "read"
    folder.mkdir()
    saver = collect.Saver(folder, "test", 1, 0)
    saver.keep(json.dumps({"result": [place]}).encode(), "places.json", "")
    history = [_inspection("one", AFTER, cited=False, counts=(0, 0))]
    saver.keep(json.dumps(history).encode(), f"inspections-p-{AFTER}.json", "")
    [visit] = PORTAL.read(folder)
    assert (visit.address, visit.city, visit.zip, visit.result) == (street, city, zip_code, "No rating")


@pytest.mark.parametrize(
    ("printed", "street", "zip_code"),
    [
        ("350 FAIR STREET WARWICK RI 02888", "350 FAIR STREET WARWICK", "02888"),
        ("805 FARMINGTON FALLS RD FARMINGTON ME 04938", "805 FARMINGTON FALLS RD FARMINGTON ME", "04938"),
        ("MOBILE UNIT", "MOBILE UNIT", ""),
        ("", "", ""),
    ],
)
def test_rhode_island_address_split(tmp_path: Path, printed: str, street: str, zip_code: str) -> None:
    """The zip comes off the end, and a state other than Rhode Island stays in the address."""
    saver = collect.Saver(tmp_path, "test", 1, 0)
    place = {"id": "p", "name": "A", "mapAddress": printed}
    report = "x.cfm?inspID=1&domainID=62&rtype=Restaurant&dsn=DHD_62&public=1"
    columns = {"0": "Inspection Date: 12-21-2026"}
    row = {"inspectionId": 1, "facilityId": "p", "printablePath": report, "columns": columns, "violations": {}}
    saver.keep(json.dumps([place]).encode(), "places-00000.json", "")
    saver.keep(json.dumps([row]).encode(), "inspections-p.json", "")
    [visit] = RHODE_ISLAND.read(tmp_path)
    assert (visit.address, visit.zip, visit.date) == (street, zip_code, "2026-12-21")


@pytest.mark.parametrize(
    ("form", "number"),
    [("Restaurant", "inspID=7"), ("Shellfish", "inspectionID=7"), ("Milk%20Plant", "mpirID=7")],
)
def test_rhode_island_report_links(tmp_path: Path, form: str, number: str) -> None:
    """Each kind of report keeps its own form and number, and loses the sign-in details."""
    saver = collect.Saver(tmp_path, "test", 1, 0)
    path = f"_templates/62/{form}/_report_full.cfm"
    printable = f"../{path}?{number}&domainID=62&userID=0&rtype={form}&dsn=DHD_62&wgunm=sysuser&public=1"
    dated = {"0": "Inspection Date: 12-21-2026"}
    nothing = {"0": "No Inspections To Display"}
    rows = [
        {"inspectionId": 7, "facilityId": "p", "printablePath": printable, "columns": dated, "violations": {}},
        {"inspectionId": 0, "facilityId": "p", "printablePath": "", "columns": nothing, "violations": {}},
    ]
    saver.keep(json.dumps([{"id": "p", "name": "A", "mapAddress": ""}]).encode(), "places-00000.json", "")
    saver.keep(json.dumps(rows).encode(), "inspections-p.json", "")
    [visit] = RHODE_ISLAND.read(tmp_path)
    asked = f"{number}&domainID=62&rtype={form.replace('%20', '+')}&dsn=DHD_62&public=1"
    assert visit.link == f"{RHODE_ISLAND.site}/{path}?{asked}"


def test_rhode_island_pauses_two_seconds(saver: collect.Saver, monkeypatch: pytest.MonkeyPatch) -> None:
    """The server answers 503 when asked faster, so a shorter configured pause is lengthened."""
    answers(monkeypatch, lambda _: [])
    waited: list[float] = []
    monkeypatch.setattr(time, "sleep", waited.append)
    RHODE_ISLAND.fetch(saver, SINCE)
    assert waited == [PAUSE_SECONDS]


@pytest.mark.parametrize(
    ("since", "today", "years"),
    [
        (date(2025, 12, 29), date(2026, 12, 29), ["2526"]),
        (date(2025, 6, 30), date(2026, 6, 30), ["2425"]),
        (date(2025, 7, 1), date(2026, 7, 1), ["2526"]),
        (date(2026, 7, 1), date(2027, 6, 30), []),
        (date(2024, 12, 1), date(2026, 12, 1), ["2425", "2526"]),
    ],
)
def test_florida_years_before_this_one(since: date, today: date, years: list[str]) -> None:
    """The district files start over on July 1, so every finished year the window touches comes from its workbook."""
    assert florida.past_years(since, today) == years
