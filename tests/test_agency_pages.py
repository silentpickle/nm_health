# Copyright (c) 2026 nm_health contributors
"""The local pages, asked for as a browser would, over a database loaded from the samples."""

import re
from argparse import Namespace
from contextlib import closing
from dataclasses import replace
from datetime import date
from pathlib import Path
from urllib.parse import quote
from wsgiref.util import setup_testing_defaults

import pytest

from nm_health import settings as settings_module
from nm_health.agencies import collect, commands, queries, store, web
from nm_health.agencies.pages import Listing
from nm_health.agencies.record import Finding, Visit
from nm_health.agencies.registry import AGENCIES
from nm_health.agencies.states import STATES
from nm_health.agencies.subjects import Subject
from nm_health.agencies.towns import searchable
from nm_health.settings import Settings
from tests.agency_samples import saved_sample

SINCE = date(2025, 12, 22)
OK, MISSING = "200 OK", "404 Not Found"
NASTY = "<script>alert(1)</script>"


@pytest.fixture(scope="module")
def settings(tmp_path_factory: pytest.TempPathFactory) -> Settings:
    """Every agency's sample, saved and loaded the way the commands do it."""
    root = tmp_path_factory.mktemp("agencies")
    made = replace(settings_module.load(), agencies_raw_dir=root / "raw", agencies_db=root / "inspections.db")
    for agency in AGENCIES.values():
        folder = made.agencies_raw_dir / agency.id
        saver = collect.start(folder, "test", 1, 0)
        saved_sample(agency.id, saver.folder)
        collect.finish(saver, folder)
        commands.load(agency, made, SINCE)
    return made


def ask(settings: Settings, path: str, query: str = "") -> tuple[str, str]:
    """The status line and page for one address."""
    environ: dict[str, str] = {}
    setup_testing_defaults(environ)
    environ |= {"PATH_INFO": path, "QUERY_STRING": query}
    said: list[str] = []

    def start(status: str, _headers: list[tuple[str, str]], *_rest: object) -> None:
        said.append(status)

    body = b"".join(web.app(settings)(environ, start))  # type: ignore[arg-type]
    return said[0], body.decode()


def test_home_leads_to_every_agency(settings: Settings) -> None:
    """The first page links to every state, those with nothing too, and each state's page to its agencies."""
    status, page = ask(settings, "/")
    assert status == OK
    assert all(f'href="/in/{code.lower()}/"' in page for code in STATES)
    listed = {code: ask(settings, f"/in/{code.lower()}/")[1] for code in STATES}
    assert all(f'href="/{about.id}/"' in listed[about.state] for about in AGENCIES.values())


@pytest.mark.parametrize("agency_id", AGENCIES)
def test_agency_and_its_places_open(settings: Settings, agency_id: str) -> None:
    """Every place link on an agency's page opens, with a source beside its inspections."""
    status, page = ask(settings, f"/{agency_id}/")
    assert status == OK
    links = set(re.findall(rf'href="(/{agency_id}/place/[^"]+)"', page))
    assert links
    for link in links:
        found, place = ask(settings, link)
        assert found == OK
        assert "Check the source" in place or agency_id == "beaumont"  # some Beaumont rows have no report


@pytest.mark.parametrize("path", ["/nowhere/", "/austin/place/none", "/austin", "/austin/place/", "/../secrets"])
def test_unknown_address_is_missing(settings: Settings, path: str) -> None:
    """Anything else is a 404 page."""
    assert ask(settings, path)[0] == MISSING


def test_every_search_word_must_match(settings: Settings) -> None:
    """Words may come from the name and the city, but all must be there."""
    with_both = ask(settings, "/search", "q=louisville+rey")[1]
    assert "EL REY" in with_both
    assert "No places found" in ask(settings, "/search", "q=rey+zzz")[1]


@pytest.mark.parametrize("text", ["%", "_", "' OR 1=1 --", "\\"])
def test_search_signs_are_plain_text(settings: Settings, text: str) -> None:
    """SQL's wildcards and quotes are searched for as themselves."""
    conn = queries.open_read_only(settings.agencies_db)
    found = queries.find_places(conn, queries.Wanted(text), 0)
    assert all(searchable(text).split()[0] in row["search"] for row in found)


def test_page_number_nonsense_is_first_page(settings: Settings) -> None:
    """A page number that isn't one shows the first page."""
    assert ask(settings, "/austin/", "page=-3")[1] == ask(settings, "/austin/")[1]


def test_searched_text_is_escaped(settings: Settings) -> None:
    """What a visitor types never becomes HTML."""
    assert NASTY not in ask(settings, "/search", f"q={quote(NASTY)}")[1]


def test_agency_text_is_escaped_and_closure_shows_next(settings: Settings, tmp_path: Path) -> None:
    """Agency text never becomes HTML, and a closure shows what came after it."""
    made = replace(settings, agencies_db=tmp_path / "one.db")
    shut = Visit(
        id="1", place_id="9", name=NASTY, address=NASTY, date="2026-01-01", result="Closure", kind=NASTY,
        score=NASTY, findings=(Finding(NASTY, NASTY, NASTY),),
    )  # fmt: skip
    conn = store.connect(made.agencies_db)
    store.load(conn, AGENCIES["san-francisco"], [shut, replace(shut, id="2", date="2026-01-03", result="Pass")], "now")
    conn.close()
    pages = [ask(made, "/san-francisco/")[1], ask(made, "/san-francisco/place/script-alert-1-script-9")[1]]
    assert all(NASTY not in page and "&lt;script&gt;" in page for page in pages)
    assert re.search(r"Closure</span>.*Next result on file: .*Pass</span> Jan 3, 2026", pages[0])


def test_window_keeps_edges_and_counts_future() -> None:
    """The first day and the day of the fetch are kept; later days are counted as slips."""
    base = Visit(id="1", place_id="9", name="A", address="", date="", result="Pass")
    days = ["2025-12-21", "2025-12-22", "2026-12-20", "2026-12-21"]
    kept, future = commands.in_window([replace(base, date=d) for d in days], days[1], days[2])
    assert [visit.date for visit in kept] == days[1:3]
    assert future == 1


def test_made_up_places_left_out() -> None:
    """Places an agency made up to try its system go; real ones with "test" in their name stay."""
    made_up = ["1 a test", "PAT'S TEST FACILITY #2", "PAT BACK OFFICE TEST", "TEST PARCEL", "zz test - contact test"]
    real = ["GOLD STAR CHILI TEST KITCHEN", "TEST OF TIME BAKERY", "MISSION SUPPORT & TEST SERVICES", "TESTA FACILITY"]
    base = Visit(id="1", place_id="9", name="", address="", date="2026-01-03", result="Pass")
    kept, left_out = commands.real_places(replace(base, name=name) for name in (*made_up, *real))
    assert [visit.name for visit in kept] == real
    assert sorted(left_out) == sorted(made_up)


def test_load_before_fetch_says_what_to_run(settings: Settings, tmp_path: Path) -> None:
    """Loading with nothing saved names the command to run."""
    empty = replace(settings, agencies_raw_dir=tmp_path)
    with pytest.raises(store.LoadError, match="agencies fetch austin"):
        commands.load(AGENCIES["austin"], empty, SINCE)


def test_subject_leads_to_places_cited(settings: Settings) -> None:
    """An agency's page counts the places cited about a subject; its link lists just those, and each says so."""
    page = ask(settings, "/chicago/")[1]
    link = re.search(r'href="/chicago/\?(about=[^"#]+)#places">([^<]+)</a> (\d+)</li>', page)
    assert link
    asked, subject, places = link.groups()
    cited = ask(settings, "/chicago/", asked)[1]
    assert f"Places cited: {subject}</h2>" in cited
    assert '<input type="hidden" name="about"' in cited
    found = set(re.findall(r'class="row" href="([^"]+)"', cited))
    assert len(found) == int(places)
    assert all(f'<span class="tag">{subject}</span>' in ask(settings, place)[1] for place in found)


def test_unknown_subject_is_ignored(settings: Settings) -> None:
    """A made-up subject shows every place, and never becomes HTML."""
    assert ask(settings, "/chicago/", f"about={quote(NASTY)}")[1] == ask(settings, "/chicago/")[1]


def test_pages_beside_keep_the_subject() -> None:
    """Older and newer pages stay with the search and the subject."""
    listing = Listing([], {}, "/chicago/", "cafe", 0, "Restrooms")
    assert listing.link(1) == "/chicago/?q=cafe&about=Restrooms&page=1"
    assert replace(listing, subject="").link(1) == "/chicago/?q=cafe&page=1"


def test_agency_with_only_counts_shows_no_subjects(settings: Settings) -> None:
    """Florida's data says how many violations, not which, so its page has no such list."""
    assert "What was cited" not in ask(settings, "/florida/")[1]


def test_sort_command_names_what_is_left(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The command sorts the loaded citations again and lists what has no subject, or says nothing is left."""
    monkeypatch.setattr(settings_module, "load", lambda: settings)
    monkeypatch.setattr(store, "subject_of", lambda _code, _text: None)
    commands.cmd_sort(Namespace())
    assert re.search(r"no subject:\n +\d+  [a-z-]+  ", capsys.readouterr().out)
    monkeypatch.setattr(store, "subject_of", lambda _code, _text: Subject.PESTS)
    commands.cmd_sort(Namespace())
    assert capsys.readouterr().out == "sorted; every citation has a subject\n"
    monkeypatch.undo()
    with closing(store.connect(settings.agencies_db)) as conn:
        store.sort_again(conn)
