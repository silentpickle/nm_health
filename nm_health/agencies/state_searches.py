# Copyright (c) 2026 nm_health contributors
"""Six states that let people search their inspections with the same software.

Why: docs/DESIGN.md#many-agencies-one-database
"""

import json
import re
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, groups, saved_rows, slugged, text, us_day
from nm_health.agencies.forms import Page, WrongPageError, words
from nm_health.agencies.not_food import FOOD_RULE, LODGING_RULES, OTHER_NAMES, POOL_RULES
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import GOOD, NO_GRADE, Doors, Meaning, State, StatusTable, status_table

CONTENT = "ctl00$MainContent$"  # the software puts this before the name of every field and button
GRID, CITED_PART = "MainContent_gvInspections", "MainContent_wucPublicInspectionViolations_"
AGENT = "Mozilla/5.0 (compatible; {})"  # without the first word the software sends a form that doesn't work
MOST_FOUND = 500  # a search finds no more than this, and doesn't say when there were more
US_DATE = "%m/%d/%Y"
INSPECTIONS, CITED = "inspections", "violations"
COUNT = "summaryRow"
FOUND, NONE_FOUND = re.compile(r"([\d,]+) record\(s\) found"), b"There are no records to display"
BUTTON = re.compile(r'"(ctl00[^"]+)"')
STATE_AND_ZIP = re.compile(r", [A-Z]{2} ([\d-]*)$")
NOTE_HEADING, NOTE_MARK = "Inspector Comments", "--"
CODE, RULE, NOTE = "Code", "Rule", "Comments"
TWIN = "Twin"
ON, KIND, COMPLIANCE, SCORE = "Most Recent Inspection", "Inspection Type", "Compliance", "Score"
COLUMNS = (ON, KIND, COMPLIANCE, SCORE, "Jurisdiction")  # a state that doesn't use one leaves it out
NO_RESULT = "No overall result given"
IN, OUT = "In Compliance", "Out of Compliance"
COMPLIANCES = {"In": IN, "Out": OUT, "": NO_RESULT}
PASSING = 70  # Vermont's least passing score: https://www.healthvermont.gov/environment/food-lodging/inspection-reports
BELOW_PASSING = f"Below {PASSING}, the passing score"
UNGRADED = status_table({NO_RESULT: NO_GRADE})
SCORED = status_table({NO_RESULT: NO_GRADE, BELOW_PASSING: Meaning(State.FAILING, Doors.UNKNOWN)})
Session = forms.Session[Page]


@dataclass(frozen=True)
class Search:
    """One state's search page."""

    url: str
    statuses: StatusTable
    chosen: Mapping[str, str] = field(default_factory=dict)  # what to choose in its form besides the day
    passing: int = 0  # the least score that passes, where the state sets one
    other_rules: re.Pattern[str] | None = None  # where its list mixes in pools or hotels: what only they are cited for

    def fetch(self, saver: Saver, since: date) -> None:
        """Save each day's inspections, and what was cited at those that have violations."""
        session = Session(saver, AGENT.format(saver.user_agent), Page)
        blank = session.ask(self.url)
        for passed in range((today_utc().date() - since).days + 1):
            day = since + timedelta(days=passed)
            rows = self._day(session, blank, day)
            saver.keep(json.dumps(rows).encode(), f"{INSPECTIONS}-{day}.json", self.url)

    def _day(self, session: Session, blank: Page, day: date) -> list[Row]:
        """Why a day at a time: docs/DESIGN.md#many-agencies-one-database."""
        dates = {f"dteInspection{end}Date$txtDate": day.strftime(US_DATE) for end in ("Begin", "End")}
        page = _press(session, blank, {**self.chosen, **dates, "btnSearch": "Search"})
        total = _found(page)
        rows = self._rows(session, page, [])
        number = 1
        while len(rows) < total:
            number += 1
            page = _turn(session, page, number)
            rows += self._rows(session, page, rows)
        forms.expect_all(f"{self.url} on {day}", len(rows), total)
        return rows

    def _rows(self, session: Session, page: Page, earlier: list[Row]) -> list[Row]:
        """The page's inspections; `earlier` are the same day's from the pages before."""
        rows: list[Row] = []
        for cells in _listed(page):
            row = _told_apart(_row(cells), [*earlier, *rows])
            self._save_violations(session, page, row, cells)
            rows.append(row)
        return rows

    def _save_violations(self, session: Session, page: Page, row: Row, cells: list[HtmlElement]) -> None:
        button = _violations_button(cells)
        if not button:
            return

        def ask() -> list[Row]:
            shown = session.ask(page.url, {**page.filled(), "__EVENTTARGET": button}, lambda p: _expect_shown(p, row))
            return [{**cited, "Key": _key(row)} for cited in _cited(shown)]

        forms.once(session.saver, f"{CITED}-{_key(row)}.json", self.url, ask)

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per inspection."""
        cited = groups(saved_rows(folder, CITED), "Key")
        rows = {_key(row): row for row in saved_rows(folder, INSPECTIONS)}
        food = {key: row for key, row in rows.items() if self._is_food(row, cited.get((key,), []))}
        if len(food) < len(rows):
            sys.stderr.write(
                f"{self.url}: {len(rows) - len(food)} inspections of pools, hotels and the like left out\n"
            )
        yield from (self._visit(row, key, cited.get((key,), [])) for key, row in food.items())

    def _is_food(self, row: Row, cited: list[Row]) -> bool:
        if self.other_rules is None:
            return True
        rules = [text(found, RULE) for found in cited]
        if any(FOOD_RULE.search(rule) for rule in rules):
            return True
        return not (OTHER_NAMES.search(text(row, "Name")) or any(self.other_rules.search(rule) for rule in rules))

    def _result(self, row: Row) -> str:
        """The state's own word, or that its score doesn't pass. A passing score alone isn't a pass in Vermont."""
        if self.passing and text(row, SCORE) and int(text(row, SCORE)) < self.passing:
            return BELOW_PASSING
        compliance = text(row, COMPLIANCE)
        return COMPLIANCES.get(compliance, compliance)

    def _visit(self, row: Row, key: str, cited: list[Row]) -> Visit:
        address = text(row, "Address")
        zip_code = STATE_AND_ZIP.search(address)
        return Visit(
            id=key,
            place_id=_place_id(row),
            name=text(row, "Name"),
            address=address,  # street and town, which nothing separates
            zip=zip_code[1] if zip_code else "",
            date=us_day(row, ON),
            kind=text(row, KIND),
            result=self._result(row),
            score=text(row, SCORE),
            link=self.url,
            findings=tuple(Finding(text(v, RULE), text(v, CODE), text(v, NOTE)) for v in cited),
        )


def _press(session: Session, page: Page, typed: Mapping[str, str]) -> Page:
    filled = {**page.filled(), **{CONTENT + name: value for name, value in typed.items()}}
    return session.ask(page.url, filled, _expect_answer)


def _expect_answer(page: Page) -> None:
    if NONE_FOUND not in page.body and not page.tree.find_class(COUNT):
        msg = f"{page.url}: the search gave neither inspections nor word that there are none"
        raise WrongPageError(msg)


def _turn(session: Session, page: Page, number: int) -> Page:
    turned = {"__EVENTTARGET": f"{CONTENT}gvInspections", "__EVENTARGUMENT": f"Page${number}"}
    return session.ask(page.url, {**page.filled(), **turned}, lambda shown: _expect_page(shown, number))


def _expect_page(page: Page, number: int) -> None:
    pager = f"//table[@id='{GRID}']/tr[contains(@class, 'GridPager')]"  # not a place's own, inside its row
    current = [words(span) for span in page.tree.xpath(f"{pager}//span")]
    if current != [str(number)]:
        msg = f"{page.url}: asked for page {number} and was shown {current}"
        raise WrongPageError(msg)


def _found(page: Page) -> int:
    """How many inspections the search found."""
    counts = page.tree.find_class(COUNT)
    if not counts:
        return 0
    printed = words(counts[0])
    found = FOUND.search(printed)
    total = int(found[1].replace(",", "")) if found else MOST_FOUND
    if total >= MOST_FOUND:
        msg = f"{page.url}: {printed!r} may leave some out: it never shows more than {MOST_FOUND}"
        raise SourceError(msg)
    return total


def _listed(page: Page) -> Iterator[list[HtmlElement]]:
    """The cells of each inspection, without the rows of headings and page numbers."""
    for row in page.tree.xpath(f"//table[@id='{GRID}']/tr[@nonformattednameaddress]"):
        yield list(row)


def _row(cells: list[HtmlElement]) -> Row:
    """What the row says about one inspection, without the place's phone or its earlier inspections."""
    line = cells[0].getparent()
    [head] = line.getparent().xpath("./tr[th]")
    shown = {
        words(heading): words(cell) for heading, cell in zip(head, cells, strict=True) if words(heading) in COLUMNS
    }
    numbers = line.xpath("./td/a[@inspectionsequencekey]")  # none at a place's first inspection
    ids = {"Place": numbers[0].get("inspectionsequencekey"), "Inspection": numbers[0].get("key")} if numbers else {}
    return {"Name": cells[0].text.strip(), "Address": cells[0].find("div").text.strip(), **ids, **shown}


def _violations_button(cells: list[HtmlElement]) -> str:
    """The name of the button that shows what was cited; "" when nothing was."""
    links = (link for cell in cells for link in cell.iterchildren("a") if "lnkViolations" in link.get("id", ""))
    named = (BUTTON.search(link.get("href")) for link in links if words(link))
    return next((found[1] for found in named if found), "")


def _printed(page: Page, part: str) -> str:
    return " ".join(words(found) for found in page.tree.xpath(f"//*[@id='{CITED_PART}{part}']"))


def _expect_shown(page: Page, row: Row) -> None:
    header, place = _printed(page, "lblHeader"), _printed(page, "lblFacilityInformation")
    day = "/".join(part.lstrip("0") for part in text(row, ON).split("/"))  # the list says 01/02, this page 1/2
    if header.split()[-1:] != [day] or not place.startswith(text(row, "Name")):
        msg = f"asked for {row['Name']!r} on {row[ON]} and was shown {place!r}, {header!r}"
        raise WrongPageError(msg)


def _cited(page: Page) -> list[Row]:
    """Each violation: its code, the rule in words, and what the inspector wrote."""
    codes = page.tree.xpath(f"//span[starts-with(@id, '{CITED_PART}rptViolations_lblRegulatorCodeType_')]")
    if not codes:
        msg = f"{page.url}: an inspection listed with violations shows none"
        raise SourceError(msg)
    return [_violation(code) for code in codes]


def _violation(code: HtmlElement) -> Row:
    cell = code.getparent()
    [rule] = cell.xpath("./div[contains(@id, 'pnlCodeExplanation')]/div/div")
    notes = cell.xpath("./div[contains(@id, 'pnlComments')]")
    note = words(notes[0]).removeprefix(NOTE_HEADING).strip().removeprefix(NOTE_MARK) if notes else ""
    return {CODE: words(code), RULE: words(rule), NOTE: note.strip()}


def _place_id(row: Row) -> str:
    """The state's number for the place; a place inspected only once shows none."""
    return text(row, "Place") or slugged(text(row, "Name"), text(row, "Address"))


def _unnumbered_key(row: Row) -> str:
    return slugged(_place_id(row), text(row, KIND), text(row, COMPLIANCE), text(row, SCORE))


def _told_apart(row: Row, earlier: list[Row]) -> Row:
    """Number the second and later of a day's inspections that look the same: two licenses at one address."""
    if text(row, "Inspection"):
        return row
    same = sum(_unnumbered_key(other) == _unnumbered_key(row) for other in earlier)
    return {**row, TWIN: same + 1} if same else row


def _key(row: Row) -> str:
    """The day, and the state's number for the inspection or, without one, everything the list says of it."""
    number = text(row, "Inspection") or slugged(_unnumbered_key(row), text(row, TWIN))
    return f"{us_day(row, ON)}-{number}"


def _agency(slug: str, covers: tuple[str, str], name: str, search: Search, caution: str) -> Agency:
    area, state = covers
    return Agency(
        id=slug,
        name=name,
        area=area,
        state=state,
        page_url=search.url,
        statuses=search.statuses,
        undefined=(IN, OUT) if search.statuses is WYOMING else (),
        fetch=search.fetch,
        read=search.read,
        caution=caution,
    )


SEARCH = "Inspection/PublicInspectionSearch.aspx"
NO_CLOSURES = "It doesn't mark closures."
# What Out means: https://www.pa.gov/agencies/pda/food/food-safety/retail-food-inspection-reports.html
PENNSYLVANIA = status_table({IN: GOOD, OUT: Meaning(State.FAILING, Doors.UNKNOWN), NO_RESULT: NO_GRADE})
# Wyoming doesn't define it, beyond that violations must be corrected within 10 or 90 days.
WYOMING = status_table({IN: GOOD, OUT: Meaning(State.FIXES_OWED, Doors.UNKNOWN), NO_RESULT: NO_GRADE})

AGENCIES = (
    _agency(
        "arkansas",
        ("Arkansas", "AR"),
        "Arkansas Department of Health",
        Search(f"https://foodserviceprod.adh.arkansas.gov/Web/{SEARCH}", UNGRADED),
        f"The state publishes what each inspection found, with no overall result. {NO_CLOSURES}",
    ),
    _agency(
        "north-dakota",
        ("North Dakota, except places inspected by some cities and counties", "ND"),
        "North Dakota Health and Human Services",
        Search(f"https://fims.doh.nd.gov/Web/{SEARCH}", UNGRADED, other_rules=LODGING_RULES),
        "The state publishes what each inspection found, with no overall result, and promises only the two newest "
        f"inspections of a place. Hotels and campgrounds are listed too; we leave out those we can tell. {NO_CLOSURES}",
    ),
    _agency(
        "pennsylvania",
        ("Pennsylvania, except places inspected by some cities and counties", "PA"),
        "Pennsylvania Department of Agriculture",
        Search(f"https://www.pafoodsafety.pa.gov/Web/{SEARCH}", PENNSYLVANIA),
        "A place in compliance may still have had violations, if the serious ones were corrected during the inspection. "
        f"Out of compliance means another inspection follows, not that the place closed. {NO_CLOSURES}",
    ),
    _agency(
        "south-dakota",
        ("South Dakota, except Sioux Falls", "SD"),
        "South Dakota Department of Health",
        Search(f"https://sddoh.safefoodinspection.com/{SEARCH}", UNGRADED, {"ddlClassification": "Food"}),
        "Scores start at 100 and lose points for violations. The state sets no passing score; below 80 it may inspect "
        f"again. {NO_CLOSURES}",
    ),
    _agency(
        "vermont",
        ("Vermont", "VT"),
        "Vermont Department of Health",
        Search(f"https://vtdoh.safefoodinspection.com/{SEARCH}", SCORED, passing=PASSING),
        f"To pass, a place needs {PASSING} or more and every critical violation corrected; only the score is shown here. "
        f"The violations are in the state's own report, a PDF. {NO_CLOSURES}",
    ),
    _agency(
        "wyoming",
        ("Wyoming, except places inspected by some cities and counties", "WY"),
        "Wyoming Department of Agriculture",
        Search(f"https://wda.safefoodinspection.com/{SEARCH}", WYOMING, other_rules=POOL_RULES),
        "The state doesn't say what puts a place out of compliance, and lists no follow-up visits, so a problem fixed "
        f"since may still show. {NO_CLOSURES}",
    ),
)
