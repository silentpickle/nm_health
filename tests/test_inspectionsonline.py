# Copyright (c) 2026 nm_health contributors
"""inspectionsonline.us: searching past its limit, reading places and reports, and asking only for what is new."""

import gzip
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from nm_health.agencies import collect, forms, inspectionsonline
from nm_health.agencies.collect import SourceError
from nm_health.agencies.forms import Page, WrongPageError
from nm_health.agencies.inspectionsonline import NO_RESULT, Site
from nm_health.agencies.record import Finding

TODAY = date(2026, 3, 20)
SINCE = date(2026, 1, 1)
INSPECTED = date(2026, 3, 2)
SITE = Site("xx/testville")
SMALL_LIMIT = 3
PHONE = "505-555-0100"
RULE = "Food not protected."
NOTE = f"Saw an open bin.\n\nCall {PHONE} or chef@example.com."
RISK_FLAG = "RISK FACTOR/INTERVENTION"


@dataclass(frozen=True)
class Report:
    """One made-up inspection."""

    id: str
    day: date = INSPECTED
    kind: str = "Routine"
    flags: tuple[str, ...] = ()  # one violation for each; "" is one that isn't flagged
    counts: tuple[tuple[str, int], ...] = ((inspectionsonline.RISK, 0),)
    cited: str = ""  # the page's violations, when a test writes its own


@dataclass
class Place:
    """One made-up place."""

    id: str
    zip: str = "87101"
    changed: date = INSPECTED
    reports: list[Report] = field(default_factory=list)
    town: str = "TESTVILLE "


@dataclass
class Server:
    """Answers the three kinds of page, as far as the reader looks at them."""

    places: list[Place]
    asked: list[str] = field(default_factory=list)
    miscount: int = 0
    knows_zips: bool = True

    def send(self, url: str) -> bytes:
        """The page at the address."""
        self.asked.append(url)
        query = parse_qs(urlsplit(url).query, keep_blank_values=True)
        if "SearchView" in query:
            return self._search(query["Query"][0])
        if "OpenView" in query:
            return self._place(query["RestrictToCategory"][0])
        return self._report(query["pUNID"][0])

    def searches(self) -> int:
        """How many searches were made."""
        return sum("SearchView" in url for url in self.asked)

    def _search(self, query: str) -> bytes:
        places = self.places if self.knows_zips else [replace(p, zip="") for p in self.places]
        found = [p for p, asked in zip(self.places, places, strict=True) if _all_match(asked, query)]
        found = found[: inspectionsonline.MOST_FOUND]
        lines = "".join(_listed_line(place) for place in found)
        return _html(
            f"<h4>{len(found) + self.miscount} documents found</h4><hr>{lines}"
            f"<form><input name='Query' value='{query}'></form>"
        )

    def _place(self, number: str) -> bytes:
        [place] = [p for p in self.places if p.id == number]
        lines = "".join(_place_line(report) for report in place.reports)
        head = "<DIV class='gt row'><DIV class='h2 column1'>Inspection Type</DIV></DIV>"
        return _html(f"<form><DIV ID='vwTbl'>{head}{lines}</DIV><input name='xx_UNID' value='{number}'></form>")

    def _report(self, number: str) -> bytes:
        [report] = [r for p in self.places for r in p.reports if r.id == number]
        said = [
            ("Phone No.:", PHONE),
            ("Inspection Date", report.day.strftime("%d %B, %Y")),
            ("Inspection Type", report.kind),
            *((label, str(count)) for label, count in report.counts),
        ]
        lines = "".join(f"<TR><TD>{label}</TD><TD>{value}</TD></TR>" for label, value in said)
        cited = (
            report.cited
            or "".join(_violation(flag) for flag in report.flags)
            or "<TR><TD COLSPAN=2>No Violations</TD></TR>"
        )
        return _html(f"<TABLE><TR><TD colspan=3>TEST CAFE - Inspection Report</TD></TR>{lines}</TABLE>{cited}")


def _all_match(place: Place, query: str) -> bool:
    return all(_matches(place, clause) for clause in query.split(" AND "))


def _matches(place: Place, clause: str) -> bool:
    if clause.startswith("NOT "):
        return not _matches(place, clause.removeprefix("NOT "))
    if clause.startswith("[_RevisionDate]>"):
        return place.changed > datetime.strptime(clause.partition(">")[2], "%m/%d/%Y").replace(tzinfo=UTC).date()
    if clause.startswith("[fld_FPCode]"):
        wanted = clause.rsplit(maxsplit=1)[-1]
        return place.zip.startswith(wanted[:-1]) if wanted.endswith("*") else place.zip == wanted
    return clause == inspectionsonline.FOOD


def _html(body: str) -> bytes:
    return f"<html><body>{body}</body></html>".encode()


def _listed_line(place: Place) -> str:
    href = f"/x/inspect.nsf/vw?OpenView&RestrictToCategory={place.id}"
    return (
        f"<TABLE WIDTH=100%><TR><TD><A HREF='{href}'>TEST CAFE {place.id}</A></TD><TD></TD>"
        f"<TD><A HREF={href}>1 MAIN ST, {place.town}{place.zip}</A></TD></TR></TABLE>"
    )


def _place_line(report: Report) -> str:
    link = f"<A HREF=/x/inspect.nsf/(d)?OpenAgent&pUNID={report.id}>"
    cells = (report.kind, report.day.strftime("%m/%d/%Y"), "1 RFI", "99.1")
    inside = "".join(f"<DIV class='gt'> {link}{cell}</A></DIV>" for cell in cells)
    return f"<DIV class='gt row'>{inside}</DIV>"


def _violation(
    flag: str, code: str = "3-305.11", due: str = "Corrected On Site", advice: str = "Cover it.", note: str = NOTE
) -> str:
    return (
        f"<TABLE><TR><TD>{code}</TD><TD><TABLE>"
        f"<TR><TD COLSPAN=2><I>{RULE}</I></TD></TR>"
        f"<TR><TD><B>{flag}</B></TD><TD><B>{due}</B></TD></TR>"
        f"<TR><TD COLSPAN=2><B>RECOMMENDED RESOLUTION:</B> {advice}</TD></TR>"
        f"<TR><TD COLSPAN=2><B>{inspectionsonline.NOTE_HEADING}</B> {note}</TD></TR>"
        "</TABLE></TD></TR></TABLE>"
    )


@pytest.fixture(autouse=True)
def quiet(monkeypatch: pytest.MonkeyPatch) -> None:
    """A known time, and no waiting."""
    monkeypatch.setattr(inspectionsonline, "today_utc", lambda: datetime(2026, 3, 20, 12, tzinfo=UTC))
    monkeypatch.setattr(inspectionsonline, "PAUSE_SECONDS", 0)
    monkeypatch.setattr(collect, "RETRY_WAITS", (0, 0))


def _serve(monkeypatch: pytest.MonkeyPatch, places: list[Place]) -> Server:
    server = Server(places)

    def send(_session: forms.Session[Page], url: str, _form: bytes | None) -> Page:
        return Page(url, server.send(url))

    monkeypatch.setattr(forms.Session, "_send", send)
    return server


def _fetch(folder: Path, since: date = SINCE) -> None:
    saver = collect.start(folder, "archiver/1", 1, 0)
    SITE.fetch(saver, since)
    collect.finish(saver, folder)


def _read_violation(folder: Path, monkeypatch: pytest.MonkeyPatch, cited: str) -> Finding:
    """The one violation of an inspection whose page holds this."""
    _serve(monkeypatch, [_cafe("P1", Report("I1", counts=((inspectionsonline.RISK, 1),), cited=cited))])
    _fetch(folder / "a")
    [visit] = SITE.read(folder / "a")
    [finding] = visit.findings
    return finding


def _cafe(number: str = "P1", *reports: Report) -> Place:
    return Place(number, reports=list(reports) or [Report(f"I-{number}")])


def test_inspection_with_violations_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A visit has the place's details, the rule, the note without phone or email, and the agency's flag."""
    report = Report("I1", flags=(RISK_FLAG, ""), counts=((inspectionsonline.RISK, 1),))
    _serve(monkeypatch, [_cafe("P1", report)])
    _fetch(tmp_path / "a")
    [visit] = SITE.read(tmp_path / "a")
    assert (visit.id, visit.place_id, visit.date, visit.kind, visit.result) == (
        "I1",
        "P1",
        INSPECTED.isoformat(),
        "Routine",
        NO_RESULT,
    )
    assert (visit.name, visit.address, visit.city, visit.zip) == ("TEST CAFE P1", "1 MAIN ST", "TESTVILLE", "87101")
    assert visit.link == SITE.inspection_url("I1")
    assert visit.score == ""
    assert [(f.code, f.text, f.serious) for f in visit.findings] == [
        ("3-305.11", RULE, True),
        ("3-305.11", RULE, False),
    ]
    assert visit.findings[0].note == (
        "Saw an open bin. Call [phone removed] or [email removed]. Recommended resolution: Cover it. Corrected on site."
    )


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        (("Corrected On Site", "", ""), "Corrected on site."),
        (("Comply by : Sep 27, 2026", "Datemark every item.", ""), "Recommended resolution: Datemark every item."),
        (("Comply by : Sep 27, 2026", "", "Saw an open bin."), "Saw an open bin."),
        (("Comply by : Sep 27, 2026", "", ""), ""),
    ],
    ids=["corrected", "advice only", "note only", "nothing written"],
)
def test_note_parts_left_blank(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, written: tuple[str, str, str], shown: str
) -> None:
    """Only what the inspector filled in is shown; Idaho's write under the resolution and nowhere else."""
    due, advice, note = written
    finding = _read_violation(tmp_path, monkeypatch, _violation(RISK_FLAG, due=due, advice=advice, note=note))
    assert finding.note == shown


@pytest.mark.parametrize(
    ("printed", "code"),
    [
        ("_7-204.11__SANITIZERS,", "7-204.11"),
        ("_8-304.11__RESPONSBILITIES", "8-304.11"),
        ("3-501.16(A)(2)", "3-501.16(A)(2)"),
        ("37.110.330 (1)", "37.110.330 (1)"),
    ],
)
def test_code_with_its_name_attached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, printed: str, code: str) -> None:
    """Idaho Falls runs some codes together with the rule's first word."""
    assert _read_violation(tmp_path, monkeypatch, _violation(RISK_FLAG, code=printed)).code == code


def test_private_and_hidden_things_not_saved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No phone, email or hidden score reaches a saved file."""
    report = Report("I1", flags=(RISK_FLAG,), counts=((inspectionsonline.RISK, 1),))
    _serve(monkeypatch, [_cafe("P1", report)])
    _fetch(tmp_path / "a")
    saved = b"".join(gzip.decompress(path.read_bytes()) for path in (tmp_path / "a").glob("*.gz"))
    for private in (PHONE, "chef@example.com", "99.1"):
        assert private.encode() not in saved


def test_clean_inspection_critical_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A report saying there are no violations reads as none."""
    counts = ((inspectionsonline.CRITICAL, 0), (inspectionsonline.NON_CRITICAL, 0))
    _serve(monkeypatch, [_cafe("P1", Report("I1", counts=counts))])
    _fetch(tmp_path / "a")
    [visit] = SITE.read(tmp_path / "a")
    assert visit.findings == ()


@pytest.mark.parametrize(
    ("counts", "shown"),
    [
        (((inspectionsonline.RISK, 1),), [("Risk factor", 1, True)]),
        (
            ((inspectionsonline.CRITICAL, 3), (inspectionsonline.NON_CRITICAL, 2)),
            [("Critical", 3, True), ("Non-critical", 2, False)],
        ),
        (((inspectionsonline.CRITICAL, 0), (inspectionsonline.NON_CRITICAL, 2)), [("Non-critical", 2, False)]),
    ],
    ids=["risk_factor", "both_kinds", "minor_only"],
)
def test_counted_violation_not_described(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    counts: tuple[tuple[str, int], ...],
    shown: list[tuple[str, int, bool]],
) -> None:
    """A report that counts violations and lists "No Violations" isn't shown as clean."""
    _serve(monkeypatch, [_cafe("P1", Report("I1", counts=counts))])
    _fetch(tmp_path / "a")
    [visit] = SITE.read(tmp_path / "a")
    expected = [(forms.UNDESCRIBED.format(kind, number), serious) for kind, number, serious in shown]
    assert [(finding.text, finding.serious) for finding in visit.findings] == expected


@pytest.mark.parametrize(
    "counts",
    [
        ((inspectionsonline.RISK, 2),),
        ((inspectionsonline.CRITICAL, 2), (inspectionsonline.NON_CRITICAL, 0)),
        (),
    ],
)
def test_violation_counts_that_differ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, counts: tuple[tuple[str, int], ...]
) -> None:
    """A report that counts more serious violations than were read, or prints no count, stops the fetch."""
    _serve(monkeypatch, [_cafe("P1", Report("I1", flags=("CRITICAL",), counts=counts))])
    with pytest.raises(SourceError):
        _fetch(tmp_path / "a")


def test_more_counted_than_listed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen in Ogden: the rest is said to be undescribed; a rule on the page that wasn't read stops the fetch."""
    counts = ((inspectionsonline.CRITICAL, 1), (inspectionsonline.NON_CRITICAL, 2))
    report = Report("I1", counts=counts, cited=_violation("CRITICAL"))
    _serve(monkeypatch, [_cafe("P1", report)])
    _fetch(tmp_path / "a")
    [visit] = SITE.read(tmp_path / "a")
    assert [f.text for f in visit.findings] == [RULE, forms.UNDESCRIBED.format("Non-critical", 2)]
    unread = replace(report, cited=f"{report.cited}<TABLE><TR><TD><I>{RULE}</I></TD></TR></TABLE>")
    _serve(monkeypatch, [_cafe("P1", unread)])
    with pytest.raises(SourceError, match="wasn't"):
        _fetch(tmp_path / "b")


@pytest.mark.parametrize(
    "counts",
    [
        ((inspectionsonline.RISK, 1),),
        ((inspectionsonline.CRITICAL, 2), (inspectionsonline.NON_CRITICAL, 0)),
        ((inspectionsonline.CRITICAL, 1), (inspectionsonline.NON_CRITICAL, 1)),
    ],
    ids=["risk_short", "other_short", "critical_short"],
)
def test_count_short_of_the_list_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, counts: tuple[tuple[str, int], ...]
) -> None:
    """A report that lists more violations than it counts is shown with all it lists."""
    flags = ("CRITICAL", "CRITICAL", "")
    _serve(monkeypatch, [_cafe("P1", Report("I1", flags=flags, counts=counts))])
    _fetch(tmp_path / "a")
    [visit] = SITE.read(tmp_path / "a")
    assert len(visit.findings) == len(flags)


def test_nothing_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No places changed is a normal answer."""
    _serve(monkeypatch, [])
    _fetch(tmp_path / "a")
    assert list(SITE.read(tmp_path / "a")) == []


def test_search_count_differs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A search that lists fewer places than it says stops the fetch."""
    server = _serve(monkeypatch, [_cafe()])
    server.miscount = 1
    with pytest.raises(SourceError):
        _fetch(tmp_path / "a")


def test_full_search_split_by_zip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every place is found when one search can't hold them, with other zips and none at all."""
    monkeypatch.setattr(inspectionsonline, "MOST_FOUND", SMALL_LIMIT)
    zips = ("64101", "64102", "64111", "64112", "64113", "66101", "", "64101")
    places = [Place(f"P{n}", code, reports=[Report(f"I{n}")]) for n, code in enumerate(zips)]
    _serve(monkeypatch, places)
    _fetch(tmp_path / "a")
    assert sorted(v.place_id for v in SITE.read(tmp_path / "a")) == sorted(p.id for p in places)


def test_full_zip_split_by_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One zip with too many places is split by when their records changed."""
    monkeypatch.setattr(inspectionsonline, "MOST_FOUND", SMALL_LIMIT)
    places = [
        Place(f"P{n}", changed=INSPECTED - timedelta(days=n * 7), reports=[Report(f"I{n}")]) for n in range(SMALL_LIMIT)
    ]
    _serve(monkeypatch, places)
    _fetch(tmp_path / "a")
    assert len(list(SITE.read(tmp_path / "a"))) == SMALL_LIMIT


def test_search_that_ignores_zips_split_by_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Kansas City lists zips but finds nothing by them, so the dates of change split its list."""
    monkeypatch.setattr(inspectionsonline, "MOST_FOUND", SMALL_LIMIT)
    zips = ("64101", "64102", "66101", "64113")
    places = [Place(f"P{n}", code, INSPECTED - timedelta(days=n * 7), [Report(f"I{n}")]) for n, code in enumerate(zips)]
    _serve(monkeypatch, places).knows_zips = False
    _fetch(tmp_path / "a")
    assert sorted(v.place_id for v in SITE.read(tmp_path / "a")) == sorted(p.id for p in places)


def test_unsplittable_search_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Too many places of one zip changed on one day can't be listed."""
    monkeypatch.setattr(inspectionsonline, "MOST_FOUND", SMALL_LIMIT)
    _serve(monkeypatch, [_cafe(f"P{n}") for n in range(SMALL_LIMIT)])
    with pytest.raises(SourceError):
        _fetch(tmp_path / "a")


def test_full_place_page_stops(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A place page holding as many inspections as asked for may hide more."""
    monkeypatch.setattr(inspectionsonline, "MOST_ROWS", SMALL_LIMIT)
    _serve(monkeypatch, [_cafe("P1", *(Report(f"I{n}") for n in range(SMALL_LIMIT)))])
    with pytest.raises(SourceError):
        _fetch(tmp_path / "a")


def test_old_inspection_not_asked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Only inspections since the date are opened."""
    server = _serve(monkeypatch, [_cafe("P1", Report("new"), Report("old", SINCE - timedelta(days=1)))])
    _fetch(tmp_path / "a")
    assert [v.id for v in SITE.read(tmp_path / "a")] == ["new"]
    assert not any(url.endswith("old") for url in server.asked)


def test_later_fetch_asks_for_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A changed place is opened again, its old report isn't, and an unchanged place is carried over."""
    changed = _cafe("P1")
    server = _serve(monkeypatch, [changed, _cafe("P2")])
    server.places[1].changed = TODAY - timedelta(days=30)
    _fetch(tmp_path / "a")
    changed.changed = TODAY + timedelta(days=1)
    changed.reports.insert(0, Report("I-again", TODAY))
    monkeypatch.setattr(inspectionsonline, "today_utc", lambda: datetime(2026, 3, 22, tzinfo=UTC))
    server.asked.clear()
    _fetch(tmp_path / "a")
    assert sorted(v.id for v in SITE.read(tmp_path / "a")) == ["I-P1", "I-P2", "I-again"]
    assert server.asked[1:] == [SITE.place_url("P1"), SITE.inspection_url("I-again")]
    assert "03%2F18%2F2026" in server.asked[0]


def test_longer_window_searches_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Wanting older inspections than before searches back to that date."""
    server = _serve(monkeypatch, [_cafe()])
    _fetch(tmp_path / "a")
    server.asked.clear()
    _fetch(tmp_path / "a", SINCE - timedelta(days=10))
    assert "12%2F20%2F2025" in server.asked[0]


def test_stopped_fetch_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fetch stopped part way asks again only for what it hadn't saved, even a day later."""
    broken = Report("I2", counts=())
    server = _serve(monkeypatch, [_cafe("P1"), _cafe("P2", broken)])
    with pytest.raises(SourceError):
        _fetch(tmp_path / "a")
    server.places[1].reports = [Report("I2")]
    monkeypatch.setattr(inspectionsonline, "today_utc", lambda: datetime(2026, 3, 21, tzinfo=UTC))
    server.asked.clear()
    _fetch(tmp_path / "a")
    assert server.asked == [SITE.inspection_url("I2")]
    assert server.searches() == 0


@pytest.mark.parametrize(
    ("asked", "shown"),
    [
        ("vw_InspectionsPubSumm", _html("<form><DIV ID='vwTbl'></DIV><input name='xx_UNID' value='other'></form>")),
        ("SearchView", _html("<h4>The database is not full-text indexed.</h4>")),
        ("SearchView", _html("<h4>0 documents found</h4><form><input name='Query' value='other'></form>")),
        ("pUNID", _html("<table><tr><td>Inspection Date</td><td>01 May, 2001</td></tr></table>")),
    ],
)
def test_wrong_page_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, asked: str, shown: bytes) -> None:
    """A page for another place, search or inspection is never read."""
    server = _serve(monkeypatch, [_cafe()])
    real = server.send
    monkeypatch.setattr(server, "send", lambda url: shown if asked in url else real(url))
    with pytest.raises(WrongPageError):
        _fetch(tmp_path / "a")


@pytest.mark.parametrize(("town", "code"), [("TESTVILLE ", "87101"), ("TESTVILLE, ", "87101"), ("TESTVILLE", "")])
def test_address_forms_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, town: str, code: str) -> None:
    """The zip may follow a comma or be missing."""
    place = _cafe()
    place.town, place.zip = town, code
    _serve(monkeypatch, [place])
    _fetch(tmp_path / "a")
    [visit] = SITE.read(tmp_path / "a")
    assert (visit.address, visit.city, visit.zip) == ("1 MAIN ST", "TESTVILLE", code)


def test_agencies_listed() -> None:
    """Nine agencies, each with its own database and a caution."""
    agencies = inspectionsonline.AGENCIES
    assert len({a.id for a in agencies}) == len({a.page_url for a in agencies}) == len(agencies) == len(EXPECTED)
    assert [a.id for a in agencies] == EXPECTED
    assert all("closures aren't marked" in a.caution for a in agencies)


EXPECTED = [
    "kansas-city",
    "clay-county-mo",
    "weber-morgan-ut",
    "missoula-county",
    "gallatin-county",
    "flathead-county",
    "lewis-and-clark-county",
    "eastern-idaho",
    "southeastern-idaho",
]
