# Copyright (c) 2026 nm_health contributors
"""Oklahoma's state search: each county's places, page by page, then every inspection of each place."""

import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from datetime import date
from functools import partial
from pathlib import Path

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_json, saved_rows, slugged, us_day
from nm_health.agencies.forms import Page, WrongPageError, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import NO_GRADE, status_table
from nm_health.viewmodel import redact

URL = "https://www.phin.state.ok.us/inspections/"
PAUSE_SECONDS = 2.0
COUNTY_FIELD = "cmbCounties"
OWN_AGENCY = "Tulsa"  # its health department has its own reader
PAGE_ROWS = 15
COLUMNS = ("Name", "Address", "City", "Zip", "County")
NAME_CHARS = 12
PLACE, COUNTY = "place", "county"
WINDOW = "window-all.json"  # written when a fetch is complete
GRID = "//table[@id='dgRestaurants']"
MORE = "..."
DATE_LABEL = "Inspection Date:"
NONE_CITED = "No violations reported"
HIGHLIGHT = "#eb8d29"  # the footnote: "directly relate to causes of foodborne illnesses"
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})
Session = forms.Session[Page]


def fetch(saver: Saver, since: date) -> None:
    """Save every place of every county but Tulsa, with its inspections. The search has no dates to choose from."""
    saver.pause_seconds = PAUSE_SECONDS
    session = Session(saver, saver.user_agent, Page)
    started = _started(saver)
    home = session.ask(URL, check=_expect_form)
    for number, county in _counties(home):
        if not _carry_county(saver, number, started):
            rows = _county(session, home, number, county, started)
            saver.keep(json.dumps(rows).encode(), _summary(number, started), URL)
    window = [{"Started": started, "Since": since.isoformat()}]
    saver.keep(json.dumps(window).encode(), WINDOW, URL)


def _summary(number: str, started: str) -> str:
    return f"{COUNTY}-{number}-{started}.json"


def _carry_county(saver: Saver, number: str, started: str) -> bool:
    """Take along a county that a stopped fetch had finished: every one of its places, then its count of them."""
    summary = _summary(number, started)
    for folder in saver.earlier:
        places = [path.name.removesuffix(".gz") for path in folder.glob(f"{PLACE}-{number}-*-{started}.json.gz")]
        if (folder / f"{summary}.gz").exists() and len(places) == saved_json(folder, summary)[0]["Places"]:
            for name in (*sorted(places), summary):
                saver.reuse(URL, name)
            return True
    return False


def _started(saver: Saver) -> str:
    """The day this fetch began; a stopped one keeps it, so it asks under the same names on a later day."""
    previous = "nothing"
    for folder in saver.earlier:
        if (folder / f"{WINDOW}.gz").exists():
            previous = str(saved_json(folder, WINDOW)[0]["Started"])
            break

    def now() -> list[Row]:
        return [{"Started": today_utc().date().isoformat()}]

    return str(forms.once(saver, f"started-after-{previous}.json", URL, now)[0]["Started"])


def _expect_form(page: Page) -> None:
    if not page.tree.xpath(f"//select[@name='{COUNTY_FIELD}']"):
        msg = f"{page.url}: not the search page"
        raise WrongPageError(msg)


def _counties(home: Page) -> list[tuple[str, str]]:
    """The form's number and name of each county to ask for."""
    options = home.tree.xpath(f"//select[@name='{COUNTY_FIELD}']/option[@value!='0']")
    found = [(option.get("value", ""), words(option)) for option in options]
    kept = [county for county in found if county[1] != OWN_AGENCY]
    if len(found) - len(kept) != 1:
        msg = f"{home.url}: the list of counties doesn't name {OWN_AGENCY} once"
        raise SourceError(msg)
    return kept


def _county(session: Session, home: Page, number: str, county: str, started: str) -> list[Row]:
    """Save each of the county's places, and say how many there were."""
    seen: Counter[str] = Counter()
    for page in _pages(session, _search(session, home, number, county), county):
        for row in _listed(page):
            place = _place_id(row)
            seen[place] += 1
            digest = hashlib.sha256(place.encode()).hexdigest()[:NAME_CHARS]
            _save_place(session, page, row, f"{PLACE}-{number}-{digest}-{seen[place]}-{started}.json")
    return [{"County": county, "Places": seen.total()}]


def _search(session: Session, home: Page, number: str, county: str) -> Page:
    form = {**home.filled(), COUNTY_FIELD: number, "txtSearch": "", "cmdSearch": "Find"}

    def check(page: Page) -> None:
        _expect_list(page, county, 1)
        if page.filled().get(COUNTY_FIELD) != number:
            msg = f"{page.url}: asked for {county} County and was shown another"
            raise WrongPageError(msg)

    return session.ask(URL, form, check)


def _letters(county: str) -> str:
    """The list prints a county in capitals, and spaces may differ."""
    return "".join(filter(str.isalpha, county)).casefold()


def _current(page: Page) -> str:
    return " ".join(words(span) for span in page.tree.xpath(f"{GRID}//tr[@class='dgPager']/td/span"))


def _expect_list(page: Page, county: str, number: int) -> None:
    if _current(page) != str(number):
        msg = f"{page.url}: asked for page {number} of {county} County and was shown {_current(page)!r}"
        raise WrongPageError(msg)
    other = [row["County"] for row in _listed(page) if _letters(row["County"]) != _letters(county)]
    if other:
        msg = f"{page.url}: asked for {county} County and was shown {other[0]!r}"
        raise WrongPageError(msg)


def _listed(page: Page) -> list[Row]:
    return [_row(row) for row in page.tree.xpath(f"{GRID}//tr[@class='dgText']")]


def _row(row: HtmlElement) -> Row:
    cells = row.findall("td")
    link = row.find(".//a")
    if link is None or len(cells) != len(COLUMNS) + 1:
        msg = f"{URL}: a line of the list that isn't a place: {words(row)!r}"
        raise SourceError(msg)
    printed = dict(zip(COLUMNS, map(words, cells[:-1]), strict=True))
    return {**printed, "Target": _target(link)}


def _target(link: HtmlElement) -> str:
    """The button a "javascript:__doPostBack('name','')" link presses."""
    parts = link.get("href", "").split("'")
    if len(parts) == 1:
        msg = f"{URL}: a link without its button: {words(link)!r}"
        raise SourceError(msg)
    return str(parts[1])


def _pages(session: Session, page: Page, county: str) -> Iterator[Page]:
    """Every page of the county's list in turn; the site prints no total, so only the pager says when it ends."""
    number = 1
    listed_before: set[str] = set()
    while True:
        rows = _listed(page)
        printed = json.dumps([[row[column] for column in COLUMNS] for row in rows])
        if printed in listed_before:
            msg = f"{county} County: page {number} repeats an earlier one"
            raise SourceError(msg)
        listed_before.add(printed)
        yield page
        link = _next_link(page, county, number)
        if link is None:
            return
        forms.expect_all(f"{county} County, page {number}", len(rows), PAGE_ROWS)
        number += 1
        fields = {**page.filled(), "__EVENTTARGET": _target(link), "__EVENTARGUMENT": ""}
        page = session.ask(URL, fields, partial(_expect_list, county=county, number=number))


def _next_link(page: Page, county: str, number: int) -> HtmlElement | None:
    """The pager's link to the following page: its number, or the "..." after the last number shown."""
    later: list[HtmlElement] = page.tree.xpath(f"{GRID}//tr[@class='dgPager']/td/span/following-sibling::a")
    if not later:
        return None
    if words(later[0]) not in (str(number + 1), MORE):
        msg = f"{county} County: the pager jumps from page {number} to {words(later[0])!r}"
        raise SourceError(msg)
    return later[0]


def _place_id(row: Row) -> str:
    return slugged(row["Name"], row["Address"], row["Zip"], row["County"])


def _save_place(session: Session, listing: Page, row: Row, name: str) -> None:
    def ask() -> list[Row]:
        fields = {**listing.filled(), "__EVENTTARGET": row["Target"], "__EVENTARGUMENT": ""}
        page = session.ask(URL, fields, lambda shown: _expect_place(shown, row))
        place = {column: row[column] for column in COLUMNS}
        return [{**place, "Inspections": _inspections(page)}]

    forms.once(session.saver, name, URL, ask)


def _expect_place(page: Page, row: Row) -> None:
    """The place's page prints only its name."""
    shown = [words(name) for name in page.tree.xpath("//span[@id='lblRestName']")]
    if shown != [row["Name"]]:
        msg = f"{page.url}: asked for {row['Name']!r} and was shown {shown}"
        raise WrongPageError(msg)


def _inspections(page: Page) -> list[Row]:
    """A dated line starts each inspection; a line for each violation follows, or one saying there are none."""
    tables = page.tree.xpath("//table[@id='dgViolations']")
    if not tables:
        msg = f"{page.url}: the place's page has no table of inspections"
        raise SourceError(msg)
    dated: list[tuple[str, list[HtmlElement]]] = []
    for row in tables[0].xpath(".//tr[td]"):
        cells = row.findall("td")
        if cells[0].get("class") == "vDates":
            dated.append((_day(words(cells[0])), []))
            continue
        if not dated:
            msg = f"{page.url}: a violation before any inspection date"
            raise SourceError(msg)
        dated[-1][1].append(row)
    return [_inspection(day, rows) for day, rows in dated]


def _day(printed: str) -> str:
    if not printed.startswith(DATE_LABEL):
        msg = f"{URL}: not an inspection's date: {printed!r}"
        raise SourceError(msg)
    return us_day({"Date": printed.removeprefix(DATE_LABEL)}, "Date")


def _inspection(day: str, rows: list[HtmlElement]) -> Row:
    if not rows:
        msg = f"{URL}: the inspection of {day} has neither violations nor word that there are none"
        raise SourceError(msg)
    cited = [_finding(row) for row in rows if words(row.findall("td")[0]) != NONE_CITED]
    return {"Date": day, "Findings": cited}


def _finding(row: HtmlElement) -> Row:
    violation, note = row.findall("td")
    serious = HIGHLIGHT in row.get("style", "").casefold()
    return {"Text": words(violation), "Note": redact(words(note)), "Serious": serious}


def _expect_every_place(folder: Path) -> None:
    """Each county's count of its places against those saved."""
    saved = Counter(path.name.split("-")[1] for path in folder.glob(f"{PLACE}-*.json.gz"))
    for path in folder.glob(f"{COUNTY}-*.json.gz"):
        [county] = saved_json(folder, path.name.removesuffix(".gz"))
        forms.expect_all(f"{county['County']} County", saved[path.name.split("-")[1]], county["Places"])


def read(folder: Path) -> Iterator[Visit]:
    """One visit per dated inspection since the fetch's first day."""
    _expect_every_place(folder)
    since = saved_json(folder, WINDOW)[0]["Since"]
    different = {json.dumps(row, sort_keys=True): row for row in saved_rows(folder, PLACE)}
    ids: Counter[str] = Counter()  # two places may be printed alike, and one place inspected twice a day
    listed = ((different[key], seen) for key in sorted(different) for seen in different[key]["Inspections"])
    yield from (_visit(place, inspection, ids) for place, inspection in listed if inspection["Date"] >= since)


def _visit(place: Row, inspection: Row, ids: Counter[str]) -> Visit:
    place_id = _place_id(place)
    visit_id = f"{place_id}/{inspection['Date']}"
    ids[visit_id] += 1
    return Visit(
        id=visit_id if ids[visit_id] == 1 else f"{visit_id}/{ids[visit_id]}",
        place_id=place_id,
        name=place["Name"],
        address=place["Address"],
        city=place["City"],
        zip=place["Zip"],
        date=inspection["Date"],
        result=NO_RESULT,
        link=URL,
        findings=tuple(Finding(f["Text"], note=f["Note"], serious=f["Serious"]) for f in inspection["Findings"]),
    )


AGENCY = Agency(
    id="oklahoma",
    name="Oklahoma State Department of Health",
    area="Oklahoma outside Tulsa County",
    state="OK",
    page_url=URL,
    statuses=STATUSES,
    fetch=fetch,
    read=read,
    caution=(
        "The state gives no grade, result or inspection type and marks no closures, and two inspections of a place "
        "on one day may show as one. The violations it highlights leave out food temperatures and clean food surfaces, so "
        "one that isn't highlighted can still matter. Links open the search page, not the place."
    ),
)
