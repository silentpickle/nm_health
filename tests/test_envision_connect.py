# Copyright (c) 2026 nm_health contributors
"""Envision Connect: the capped search, each place's permits and each permit's inspections."""

import gzip
import json
import random
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from nm_health.agencies import collect, envision_connect
from nm_health.agencies.collect import Row, SourceError
from nm_health.agencies.forms import WrongPageError
from nm_health.agencies.record import Agency, Visit
from nm_health.agencies.store import newest_first
from nm_health.statuses import unlisted
from tests.agency_samples import saved_sample

NOW = datetime(2026, 3, 20, 23, 0, tzinfo=UTC)
SINCE = date(2026, 1, 1)
AGENCY, VENTURA = envision_connect.AGENCIES
CAP = 3
EACH = 2  # the questions about one place: its permits, then its inspections


def _place(number: str, name: str, zip_code: str = "98201") -> Row:
    town = f"EVERETT WA {zip_code}-1234 "
    return {"FacilityId": number, "FacilityName": name, "Address": "1 MAIN ST ", "CityStateZip": town, "LastScore": 0}


def _violation(code: str, memo: str | None = "Dirty. Call 425-555-0100 or a@b.com.") -> Row:
    return {"violation_code": code, "violation_description": f"{code} - Item {code}", "v_memo": memo}


def _inspection(number: str, day: str = "2026-03-02", *violations: Row) -> Row:
    said = {"Oid": number, "activity_date": f"{day}T00:00:00", "service": "ROUTINE INSPECTION", "score": 10.0}
    return {**said, "violations": list(violations)}


class County:
    """A made-up county: its search matches as the real one does, and shows no more than the cap."""

    def __init__(self, *places: Row) -> None:
        """Start with these places, each with one food permit."""
        self.places = sorted(places, key=lambda row: str(row["FacilityName"]))
        self.inspections: dict[str, list[Row]] = {}
        self.programs: dict[str, list[Row]] = {}
        self.asked: list[str] = []
        self.broken = ""
        self.anywhere = False  # whether a search finds its letters anywhere in a name, as Ventura's does

    def answer(self, url: str, form: bytes | None) -> object:
        """What the county says to one question."""
        call = urlsplit(url).path.rpartition("/")[2]
        asked = {key: values[0] for key, values in parse_qs(urlsplit(url).query).items()}
        self.asked.append(call)
        if call == self.broken:
            return b"<html>busy</html>"
        if call == "searchFacilities":
            return self._search(json.loads(form or b"{}"))
        if call == "programs":
            number = asked["FacilityId"]
            permit = {"ProgramId": f"PR{number}", "ProgramIdentifier": None, "ProgramCategory": "FOOD"}
            return self.programs.get(number, [permit])
        return self.inspections.get(asked["ProgramId"], [])

    def _search(self, question: Row) -> list[Row]:
        name, zips = question.get("FacilityName", ""), question["Zip"]
        return [
            row
            for row in self.places
            if (name in row["FacilityName"] if self.anywhere else row["FacilityName"].startswith(name))
            and row["CityStateZip"].split()[-1].startswith(zips)
        ][: envision_connect.MOST_FOUND]


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fixed time, a small cap and no waiting."""
    monkeypatch.setattr(envision_connect, "today_utc", lambda: NOW)
    monkeypatch.setattr(envision_connect, "MOST_FOUND", CAP)
    monkeypatch.setattr(collect, "RETRY_WAITS", ())
    monkeypatch.setattr(time, "sleep", lambda _: None)


def _serve(monkeypatch: pytest.MonkeyPatch, county: County) -> County:
    def download(url: str, _agent: str, _timeout: int, _trust: object, question: bytes | None) -> bytes:
        said = county.answer(url, question)
        return said if isinstance(said, bytes) else json.dumps(said).encode()

    monkeypatch.setattr(envision_connect, "download", download)
    return county


def _fetched(tmp_path: Path, agency: Agency = AGENCY) -> list[Visit]:
    folder = tmp_path / "agency"
    saver = collect.start(folder, "test", 1, 0)
    agency.fetch(saver, SINCE)
    collect.finish(saver, folder)
    return list(agency.read(folder))


def test_clean_and_cited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Red items are serious, notes lose phones and emails, and old inspections are left out."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST CAFE")))
    clean, old = _inspection("a"), _inspection("c", "2025-12-31")
    county.inspections["PRFA1"] = [clean, _inspection("b", "2026-02-01", _violation("27"), _violation("28", None)), old]
    first, second = _fetched(tmp_path)
    assert (first.id, first.place_id, first.result, first.score) == ("PRFA1-a", "PRFA1", "No overall result given", "")
    assert (first.name, first.address, first.city, first.zip) == ("TEST CAFE", "1 MAIN ST", "Everett", "98201-1234")
    assert first.link == "https://snohomishonline.envisionconnect.com/#/pa1/detail/FA1/PRFA1"
    assert first.findings == ()
    assert [(f.code, f.text, f.serious) for f in second.findings] == [("27", "Item 27", True), ("28", "Item 28", False)]
    assert second.findings[0].note.startswith("Dirty.")
    saved = b"".join(gzip.decompress(p.read_bytes()) for p in (tmp_path / "agency").glob("*.gz"))
    assert b"555-0100" not in saved
    assert b"a@b.com" not in saved


def test_food_permits_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A pool's permit at the same place isn't asked about, and a named food permit says which."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST INN")))
    county.programs["FA1"] = [
        {"ProgramId": "PR1", "ProgramIdentifier": "Deli", "ProgramCategory": "FOOD"},
        {"ProgramId": "PR2", "ProgramIdentifier": "Pool", "ProgramCategory": "WATER RECREATION"},
    ]
    county.inspections = {"PR1": [_inspection("a")], "PR2": [_inspection("b")]}
    assert [v.name for v in _fetched(tmp_path)] == ["TEST INN (Deli)"]


def test_full_searches_split(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A full answer is split by zip, then by name, until every place turns up."""
    names = ["CAFE", "CAFE ONE", "CAFE TWO", "DINER", "EATS", "FISH"]
    places = [_place(f"FA{n}", name) for n, name in enumerate(names)]
    county = _serve(monkeypatch, County(*places, _place("FA9", "OTHER", "98294")))
    county.inspections = {f"PR{p['FacilityId']}": [_inspection("a")] for p in county.places}
    assert sorted(v.name for v in _fetched(tmp_path)) == sorted([*names, "OTHER"])


def _ventura_names(monkeypatch: pytest.MonkeyPatch, folder: Path, names: list[str]) -> list[str]:
    """The names a Ventura fetch finds when these places share one zip."""
    county = County(*(_place(f"FA{n}", name) for n, name in enumerate(names)))
    county.anywhere = True
    county.programs = {f"FA{n}": [_permit(f"PR{n}", "RESTAURANT")] for n in range(len(names))}
    county.inspections = {f"PR{n}": [_inspection("a")] for n in range(len(names))}
    _serve(monkeypatch, county)
    return sorted(visit.name for visit in _fetched(folder, VENTURA))


@pytest.mark.parametrize("seed", range(5))
def test_every_place_found_by_parts_of_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], seed: int
) -> None:
    """However alike the names, a search that finds letters anywhere gives up every place, or says which it can't."""
    pick = random.Random(seed)  # noqa: S311 - names for a test
    names = sorted({" ".join("".join(pick.choices("AB C", k=6)).split()) for _ in range(40)})
    names = [*(name for name in names if len(name) > CAP), "CAF\u00c9"]
    found = _ventura_names(monkeypatch, tmp_path, names)
    said = capsys.readouterr().err
    assert all(f"just {name!r}" in said for name in set(names) - set(found))
    assert len(found) >= len(names) - 1


def test_name_that_could_hide_is_said(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A place named just "CAFE" can hide behind a full answer of longer names, so the fetch says so."""
    longer = ["A CAFE", "B CAFE", "BB CAFE"]
    assert "CAFE" not in _ventura_names(monkeypatch, tmp_path, [*longer, "CAFE"])
    assert "a place named just 'CAFE' would be missing" in capsys.readouterr().err


def test_nothing_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A county with no places is read as empty."""
    _serve(monkeypatch, County())
    assert _fetched(tmp_path) == []


@pytest.mark.parametrize(
    ("names", "said"),
    [(["SAME"] * CAP, "no way left to split"), (["A\u00e9", "A\u00e8", "A\u00ea"], "a character we don't ask for")],
    ids=["same_name", "unknown_letter"],
)
def test_search_cannot_split(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, names: list[str], said: str) -> None:
    """A full search that can't be narrowed to everything it showed stops the fetch."""
    _serve(monkeypatch, County(*(_place(f"FA{n}", name) for n, name in enumerate(names))))
    with pytest.raises(SourceError, match=said):
        _fetched(tmp_path)


def test_place_not_asked_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A search answered with another zip's place is wrong."""
    county = _serve(monkeypatch, County())
    monkeypatch.setattr(county, "_search", lambda _question: [_place("FA1", "TEST CAFE")])
    with pytest.raises(WrongPageError):
        _fetched(tmp_path)


def test_not_a_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A page in place of the answer is never read as empty."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST CAFE")))
    county.broken = "inspections"
    with pytest.raises(WrongPageError):
        _fetched(tmp_path)


def test_stopped_past_midnight(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stopped fetch asks only what it lacks, and the one after a finished fetch asks again."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST CAFE")))
    county.broken = "inspections"
    with pytest.raises(WrongPageError):
        _fetched(tmp_path)
    before = len(county.asked)
    county.broken = ""
    monkeypatch.setattr(envision_connect, "today_utc", lambda: NOW + timedelta(days=1))
    _fetched(tmp_path)
    assert county.asked[before:] == ["inspections"]
    before = len(county.asked)
    _fetched(tmp_path)
    assert county.asked[before:].count("programs") + county.asked[before:].count("inspections") == EACH


def test_sample_reads(tmp_path: Path) -> None:
    """The real rows have violations, a clean inspection and only the listed word."""
    visits = list(AGENCY.read(saved_sample("snohomish-county", tmp_path)))
    assert any(v.findings for v in visits)
    assert any(not v.findings for v in visits)
    assert {v.result for v in visits} == {envision_connect.NO_RESULT}


def _record(code: str, text: str) -> Row:
    return {"violation_code": code, "violation_description": text, "v_memo": ""}


def _permit(program: str, description: str, category: str = "FOOD PROGRAM") -> Row:
    said = {"ProgramId": program, "ProgramIdentifier": None, "ProgramCategory": category}
    return {**said, "FinDescription": description}


@pytest.mark.parametrize(
    ("codes", "result", "order"),
    [
        (["9998", "2343"], "PERMIT SUSPENDED", "1"),
        (["9990"], "OWNER INITIATED CLOSURE", "1"),
        (["9994"], "PERMIT REINSTATED", "2"),
        (["9998", "9994"], "PERMIT REINSTATED", "2"),
        (["9996", "2343"], "No overall result given", ""),
    ],
    ids=["suspended", "owner_closed", "reinstated", "lifted_same_report", "repeat_only"],
)
def test_ventura_result_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, codes: list[str], result: str, order: str
) -> None:
    """Ventura's numbered records decide the result; only suspensions and closures are serious."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST CAFE")))
    county.programs["FA1"] = [_permit("PR1", "RESTAURANT")]
    county.inspections["PR1"] = [_inspection("a", "2026-03-02", *(_record(code, "Said") for code in codes))]
    [visit] = _fetched(tmp_path, VENTURA)
    assert (visit.result, visit.order) == (result, order)
    assert [f.serious for f in visit.findings] == [code in {"9998", "9990"} for code in codes]


def test_ventura_unknown_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A record number we don't know becomes a word the status table lacks, so loading leaves it out by name."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST CAFE")))
    county.programs["FA1"] = [_permit("PR1", "RESTAURANT")]
    county.inspections["PR1"] = [_inspection("a", "2026-03-02", _record("9999", "PERMIT REVOKED"))]
    [visit] = _fetched(tmp_path, VENTURA)
    assert visit.result == "9999 PERMIT REVOKED"
    assert unlisted(VENTURA.statuses, [visit.result]) == [visit.result]


def test_ventura_nothing_cited(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Records that nothing was seen, was corrected or was released from impound aren't violations."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST CAFE")))
    county.programs["FA1"] = [_permit("PR1", "RESTAURANT")]
    records = (_record(code, "Said") for code in ("9991", "9992", "9995", "9997"))
    county.inspections["PR1"] = [_inspection("a", "2026-03-02", *records)]
    [visit] = _fetched(tmp_path, VENTURA)
    assert visit.findings == ()


def test_ventura_permits_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Home kitchens and other programs aren't asked about, and two unnamed permits are told apart."""
    county = _serve(monkeypatch, County(_place("FA1", "TEST INN")))
    county.programs["FA1"] = [
        _permit("PR1", "RESTAURANT"),
        _permit("PR2", "BAR SECTION"),
        _permit("PR3", "COTTAGE FOOD TYPE A"),
        _permit("PR4", "POOL", "POOL PROGRAM"),
    ]
    county.inspections = {f"PR{n}": [_inspection("a")] for n in range(1, 5)}
    assert sorted(v.name for v in _fetched(tmp_path, VENTURA)) == ["TEST INN (BAR SECTION)", "TEST INN (RESTAURANT)"]


def test_ventura_sample_reads(tmp_path: Path) -> None:
    """The county's real rows give each listed word, and a suspension comes before its same-day reinstatement."""
    visits = list(VENTURA.read(saved_sample("ventura-county", tmp_path)))
    assert unlisted(VENTURA.statuses, (v.result for v in visits)) == []
    assert {"PERMIT SUSPENDED", "OWNER INITIATED CLOSURE", "PERMIT REINSTATED"} <= {v.result for v in visits}
    same_day = [v for v in visits if v.place_id == "PR0074011"]
    assert newest_first(VENTURA, same_day)[0].result == "PERMIT REINSTATED"
