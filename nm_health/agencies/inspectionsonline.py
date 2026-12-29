# Copyright (c) 2026 nm_health contributors
"""Nine agencies on inspectionsonline.us: search for the places changed, then each place, then each inspection.

A search never finds more than 1,000 places, so a full one is split until every part is under that.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_json, saved_rows, text, us_day
from nm_health.agencies.forms import Page, WrongPageError, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import NO_GRADE, status_table
from nm_health.viewmodel import redact

SITE = "https://www.inspectionsonline.us"
PAUSE_SECONDS = 2.0
MOST_FOUND = 1000  # a search that prints this many may have left some out
MOST_ROWS = 1000  # what a place's page is asked for, at most
ZIP_DIGITS = 5
FIRST_DAY = date(1990, 1, 1)  # before any record was changed
OVERLAP_DAYS = 2  # asked again, for time zones and records changed while we fetched
STAMP = "%Y%m%dT%H%M%S"
QUERY_DATE = "%m/%d/%Y"
PRINTED_DATE = "%d %B, %Y"
NAME_CHARS = 16
FOOD = "[fld_Program] CONTAINS kw_Food"
UNIT = re.compile(r"(\S)(Unit \S)")  # the site prints "1 Main StUnit 2"
FOUND = re.compile(r"(\d+) documents? found")
PLACE_LINK = "RestrictToCategory="
INSPECTION_LINK = "pUNID="
STATE, INSPECTION = "places.json", "inspection"
CRITICAL, NON_CRITICAL = "Critical Violations", "Non-critical Violations"
RISK = "Risk Factor/Intervention (RFI) Violations"
NONE_LISTED = "No Violations"
SERIOUS = frozenset(("CRITICAL", "RISK FACTOR/INTERVENTION"))
TALLIES = ((RISK, "Risk factor", True), (CRITICAL, "Critical", True), (NON_CRITICAL, "Non-critical", False))
NOTE_HEADING = "OBSERVATIONS & CORRECTIVE ACTIONS:"
ADVICE_HEADING = "RECOMMENDED RESOLUTION:"  # the only place Idaho's inspectors write
CORRECTED = "Corrected On Site"
NAMED_CODE = re.compile(r"_(\S+?)__\S+")  # Idaho Falls prints some codes as "_7-204.11__SANITIZERS,"
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})
Session = forms.Session[Page]
Ask = Callable[[tuple[str, ...]], list[Row]]


@dataclass(frozen=True)
class Site:
    """One agency's database on the shared server."""

    path: str  # state and office, as in the address

    @property
    def base(self) -> str:
        """The database's address."""
        return f"{SITE}/{self.path}/inspect.nsf"

    def place_url(self, place: str) -> str:
        """The page listing a place's inspections."""
        return f"{self.base}/vw_InspectionsPubSumm-NT?OpenView&{PLACE_LINK}{place}&Count={MOST_ROWS}"

    def inspection_url(self, inspection: str) -> str:
        """One inspection's report."""
        return f"{self.base}/(ag_dspPubDetail)?OpenAgent&{INSPECTION_LINK}{inspection}"

    def fetch(self, saver: Saver, since: date) -> None:
        """Open the places changed since last time, and each inspection not saved before."""
        saver.pause_seconds = max(saver.pause_seconds, PAUSE_SECONDS)
        session = Session(saver, saver.user_agent, Page)
        earlier = _earlier(saver)
        started = _started(saver, self.base, earlier.get("started", ""))
        places: dict[str, Row] = dict(earlier.get("places", {}))
        for row in self._changed(session, _changed_after(earlier, since), started):
            places[row["Place"]] = {**row, "Stamp": started}
        for place, row in places.items():
            self._save_place(session, place, row["Stamp"], since)
        state = {"started": started, "since": since.isoformat(), "places": places}
        saver.keep(json.dumps(state).encode(), STATE, self.base)

    def _changed(self, session: Session, after: date, started: str) -> list[Row]:
        """Every food place whose record changed after the day."""

        def ask(clauses: tuple[str, ...]) -> list[Row]:
            query = " AND ".join(clauses)
            asked = {"Query": query, "SearchOrder": "3", "SearchMax": "0", "SearchWV": "TRUE", "SearchFuzzy": "FALSE"}
            url = f"{self.base}/SearchEstabNT?SearchView&{urlencode(asked, safe='*')}"
            name = f"list-{started}-{hashlib.sha256(query.encode()).hexdigest()[:NAME_CHARS]}.json"
            return forms.once(session.saver, name, url, lambda: _search(session, url, query))

        clauses = (FOOD, _changed_clause(after))
        found = _everything(ask, clauses, "")
        return list({row["Place"]: row for row in found}.values())

    def _save_place(self, session: Session, place: str, stamp: str, since: date) -> None:
        url = self.place_url(place)

        def ask() -> list[Row]:
            return _listed(session.ask(url, check=lambda page: _expect_place(page, place)))

        for row in forms.once(session.saver, f"place-{place}-{stamp}.json", url, ask):
            if row["Date"] >= since.isoformat():
                self._save_inspection(session, place, row)

    def _save_inspection(self, session: Session, place: str, row: Row) -> None:
        url = self.inspection_url(row["Inspection"])

        def ask() -> list[Row]:
            page = session.ask(url, check=lambda shown: _expect_inspection(shown, row))
            return [{**row, "Place": place, "Findings": _findings(page)}]

        forms.once(session.saver, f"{INSPECTION}-{row['Inspection']}.json", url, ask)

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per saved inspection."""
        places = saved_json(folder, STATE)["places"]
        for row in saved_rows(folder, INSPECTION):
            yield self._visit(row, places[row["Place"]])

    def _visit(self, row: Row, place: Row) -> Visit:
        return Visit(
            id=row["Inspection"],
            place_id=row["Place"],
            name=place["Name"],
            address=UNIT.sub(r"\1 \2", place["Street"]),
            city=place["City"],
            zip=place["Zip"],
            date=row["Date"],
            kind=row["Kind"],
            result=NO_RESULT,
            link=self.inspection_url(row["Inspection"]),
            findings=tuple(Finding(**finding) for finding in row["Findings"]),
        )


# ---------- What to ask for ----------


def _earlier(saver: Saver) -> Row:
    """What the last finished fetch knew of every place; empty before the first."""
    for folder in saver.earlier:
        if (folder / f"{STATE}.gz").exists():
            return dict(saved_json(folder, STATE))
    return {}


def _started(saver: Saver, source: str, previous: str) -> str:
    """When this fetch began; a stopped one keeps its first time, so it asks under the same names."""

    def now() -> list[Row]:
        return [{"Started": today_utc().strftime(STAMP)}]

    return text(forms.once(saver, f"started-after-{previous or 'nothing'}.json", source, now)[0], "Started")


def _changed_after(earlier: Row, since: date) -> date:
    """The last fetch's day, unless there was none or it kept less history than is wanted now."""
    if not earlier or since.isoformat() < earlier["since"]:
        return since - timedelta(days=OVERLAP_DAYS)
    return datetime.strptime(earlier["started"], STAMP).date() - timedelta(days=OVERLAP_DAYS)  # noqa: DTZ007


# ---------- Searching ----------


def _changed_clause(day: date) -> str:
    return f"[_RevisionDate]>{day.strftime(QUERY_DATE)}"


def _zip_clause(prefix: str) -> str:
    return f"[fld_FPCode] CONTAINS {prefix}{'*' if len(prefix) < ZIP_DIGITS else ''}"


def _everything(ask: Ask, clauses: tuple[str, ...], prefix: str) -> list[Row]:
    """Every match. A full answer is split by the zips it shows, plus one search for all the others.

    Kansas City's search finds nothing by zip, so there it is split by when the records changed.
    """
    rows = ask(clauses)
    if len(rows) < MOST_FOUND:
        return rows
    parts = _longer_zips(rows, prefix)
    found = [row for part in parts for row in _everything(ask, (*clauses, _zip_clause(part)), part)]
    if not found:
        return rows + _by_change(ask, clauses, FIRST_DAY, today_utc().date() + timedelta(days=OVERLAP_DAYS))
    others = (*clauses, *(f"NOT {_zip_clause(part)}" for part in parts))
    return rows + found + _everything(ask, others, prefix)


def _longer_zips(rows: list[Row], prefix: str) -> list[str]:
    """The shortest longer starts of zips that tell the rows apart; none once the prefix is a whole zip."""
    zips = {row["Zip"][:ZIP_DIGITS] for row in rows if row["Zip"].startswith(prefix)}
    zips = {code for code in zips if len(code) > len(prefix) and code.isdigit()}
    for length in range(len(prefix) + 1, ZIP_DIGITS):
        starts = {code[:length] for code in zips}
        if len(starts) > 1:
            return sorted(starts)
    return sorted(zips)


def _by_change(ask: Ask, clauses: tuple[str, ...], first: date, last: date) -> list[Row]:
    """Halve the days the records last changed in, until each half is under the limit."""
    middle = first + (last - first) // 2
    if middle == first:
        msg = f"{' AND '.join(clauses)}: {MOST_FOUND} or more changed on {last}, and no way left to split them"
        raise SourceError(msg)
    rows: list[Row] = []
    for after, until in ((first, middle), (middle, last)):
        found = ask((*clauses, _changed_clause(after), f"NOT {_changed_clause(until)}"))
        rows += found if len(found) < MOST_FOUND else found + _by_change(ask, clauses, after, until)
    return rows


def _search(session: Session, url: str, query: str) -> list[Row]:
    page = session.ask(url, check=lambda shown: _expect_search(shown, query))
    rows = [_place(line) for line in page.tree.xpath(f"//table/tr[td/a[contains(@href, '{PLACE_LINK}')]]")]
    forms.expect_all(url, len(rows), _count(page))
    return rows


def _count(page: Page) -> int:
    printed = " ".join(words(heading) for heading in page.tree.iter("h4"))
    found = FOUND.fullmatch(printed)
    if not found:
        msg = f"{page.url}: no count of what was found, but {printed!r}"
        raise WrongPageError(msg)
    return int(found[1])


def _expect_search(page: Page, query: str) -> None:
    _count(page)
    shown = page.tree.xpath("string(//input[@name='Query']/@value)")
    if shown != query:
        msg = f"{page.url}: searched for {query!r} and was shown {shown!r}"
        raise WrongPageError(msg)


def _place(line: HtmlElement) -> Row:
    """A line of the list: the name, and 'street, city zip'."""
    name, address = line.xpath(f"./td/a[contains(@href, '{PLACE_LINK}')]")
    street, _, town = words(address).rpartition(", ")
    city, _, zip_code = town.rpartition(" ")
    if not zip_code[:1].isdigit():
        city, zip_code = town, ""
    if not city:  # some print a comma before the zip too
        street, _, city = street.rpartition(", ")
    place = name.get("href").partition(PLACE_LINK)[2]
    return {"Place": place, "Name": words(name), "Street": street, "City": city, "Zip": zip_code}


# ---------- A place's page ----------


def _expect_place(page: Page, place: str) -> None:
    shown = page.tree.xpath("string(//input[@name='xx_UNID']/@value)")
    if shown != place or not page.tree.xpath("//div[@id='vwTbl']"):
        msg = f"{page.url}: asked for place {place} and was shown {shown!r}"
        raise WrongPageError(msg)


def _listed(page: Page) -> list[Row]:
    """Each inspection's number, day and type. The score beside them is never read: most agencies hide it."""
    lines = page.tree.xpath(f"//div[@id='vwTbl']/div[div/a[contains(@href, '{INSPECTION_LINK}')]]")
    if len(lines) >= MOST_ROWS:
        msg = f"{page.url}: {len(lines)} inspections, the most one page is asked for"
        raise SourceError(msg)
    return [_line(line) for line in lines]


def _line(line: HtmlElement) -> Row:
    kind, day = line.xpath("./div")[:2]
    number = kind.xpath("string(./a/@href)").partition(INSPECTION_LINK)[2]
    return {"Inspection": number, "Kind": words(kind), "Date": us_day({"day": words(day)}, "day")}


# ---------- An inspection's report ----------


def _said(page: Page) -> dict[str, str]:
    """The report's 'label, value' lines."""
    lines = page.tree.xpath("//tr[count(td) = 2 and not(td/table)]")
    return {words(label): words(value) for label, value in (line.xpath("./td") for line in lines)}


def _expect_inspection(page: Page, row: Row) -> None:
    said = _said(page)
    day, kind = said.get("Inspection Date", ""), said.get("Inspection Type", "")
    shown = datetime.strptime(day, PRINTED_DATE).date().isoformat() if day else ""  # noqa: DTZ007
    if (shown, kind) != (row["Date"], row["Kind"]):
        msg = f"{page.url}: asked for {row['Kind']!r} of {row['Date']} and was shown {kind!r} of {shown!r}"
        raise WrongPageError(msg)


def _findings(page: Page) -> list[Row]:
    """Every violation, checked against the counts the report prints."""
    found = [_finding(line) for line in page.tree.xpath("//tr[td/table]")]
    undescribed = _undescribed(page)
    if undescribed and not found:
        return undescribed
    _expect_counts(page, sum(finding["serious"] for finding in found))
    return found + _short_of(page, found)


def _undescribed(page: Page) -> list[Row]:
    """The violations a report counts while its list says there are none; seen in Helena and Ogden."""
    if not any(words(cell) == NONE_LISTED for cell in page.tree.xpath("//td[@colspan]")):
        return []
    said = _said(page)
    return [
        _counted_only(kind, said[label], serious=serious)
        for label, kind, serious in TALLIES
        if int(said.get(label, "0"))
    ]


def _counted_only(kind: str, number: str, *, serious: bool) -> Row:
    return {"text": forms.UNDESCRIBED.format(kind, number), "code": "", "note": "", "serious": serious}


def _short_of(page: Page, found: list[Row]) -> list[Row]:
    """The non-critical violations counted beyond those listed (seen in Ogden), unless the page prints a rule we didn't read."""
    said = _said(page)
    missing = int(said.get(CRITICAL, "0")) + int(said.get(NON_CRITICAL, "0")) - len(found)
    if missing <= 0:
        return []
    if any(words(rule) for rule in page.tree.xpath("//i[not(ancestor::tr[td/table])]")):
        msg = f"{page.url}: counts {missing} more violations than were read, and prints a rule that wasn't"
        raise SourceError(msg)
    return [_counted_only("Non-critical", str(missing), serious=False)]


def _expect_counts(page: Page, serious: int) -> None:
    said = _said(page)
    if RISK in said:
        forms.expect_at_least(f"{page.url} risk factors", serious, int(said[RISK]))
        return
    if CRITICAL not in said or NON_CRITICAL not in said:
        msg = f"{page.url}: the report prints no count of violations"
        raise SourceError(msg)
    forms.expect_at_least(f"{page.url} critical", serious, int(said[CRITICAL]))


def _finding(line: HtmlElement) -> Row:
    """One violation, less any phone or email the inspector typed."""
    code, cited = line.xpath("./td")
    [detail] = cited.xpath("./table")
    flags = {words(flag) for flag in detail.xpath(".//tr/td[not(@colspan)]/b")}
    return {
        "text": redact(" ".join(words(rule) for rule in detail.xpath(".//tr/td/i"))),
        "code": NAMED_CODE.sub(r"\1", words(code)),
        "note": redact(_note(detail, corrected=CORRECTED in flags)),
        "serious": bool(flags & SERIOUS),
    }


def _note(detail: HtmlElement, *, corrected: bool) -> str:
    """What the inspector saw, what they advised, and whether it was put right during the visit."""
    cells = [words(cell) for cell in detail.xpath(".//tr/td[b]")]
    advice = _under(ADVICE_HEADING, cells)
    parts = (
        _under(NOTE_HEADING, cells),
        f"Recommended resolution: {advice}" if advice else "",
        "Corrected on site." if corrected else "",
    )
    return " ".join(part for part in parts if part)


def _under(heading: str, cells: list[str]) -> str:
    return " ".join(cell.removeprefix(heading).strip() for cell in cells if cell.startswith(heading)).strip()


# ---------- The agencies ----------


def _agency(slug: str, area: str, name: str, path: str, caution: str) -> Agency:
    site = Site(path)
    return Agency(
        id=slug,
        name=name,
        area=area,
        state=path[: len("mo")].upper(),  # the address starts with it
        page_url=f"{site.base}/Search?OpenForm",
        statuses=STATUSES,
        fetch=site.fetch,
        read=site.read,
        caution=caution,
    )


NO_OUTCOME = "Reports list violations with no overall result, and closures aren't marked."
HIDDEN = f"The county doesn't publish its scores or grades. {NO_OUTCOME}"
COUNTS_LEFT_OUT = f"The district's score columns aren't defined, so they are left out. {NO_OUTCOME}"

AGENCIES = (
    _agency(
        "kansas-city",
        "Kansas City, Missouri",
        "Kansas City Health Department",
        "mo/usakansascity",
        f"The city doesn't publish its scores or grades. {NO_OUTCOME}",
    ),
    _agency("clay-county-mo", "Clay County, Missouri", "Clay County Public Health Center", "mo/clayliberty", HIDDEN),
    _agency(
        "weber-morgan-ut",
        "Weber and Morgan counties, Utah",
        "Weber-Morgan Health Department",
        "ut/weberogden",
        f"The department doesn't publish its scores or grades. {NO_OUTCOME}",
    ),
    _agency(
        "missoula-county",
        "Missoula County, Montana",
        "Missoula Public Health",
        "mt/missoulamissoula",
        HIDDEN,
    ),
    _agency(
        "gallatin-county",
        "Gallatin County, Montana",
        "Gallatin City-County Health Department",
        "mt/gallatinbozeman",
        HIDDEN,
    ),
    _agency(
        "flathead-county",
        "Flathead County, Montana",
        "Flathead City-County Health Department",
        "mt/flatheadkalispell",
        HIDDEN,
    ),
    _agency(
        "lewis-and-clark-county",
        "Lewis and Clark County, Montana",
        "Lewis and Clark Public Health",
        "mt/lewisandclarkhelena",
        HIDDEN,
    ),
    _agency(
        "eastern-idaho",
        "Eastern Idaho (the Idaho Falls health district)",
        "Eastern Idaho Public Health",
        "id/bonnevilleidahofalls",
        COUNTS_LEFT_OUT,
    ),
    _agency(
        "southeastern-idaho",
        "Southeastern Idaho (the Pocatello health district)",
        "Southeastern Idaho Public Health",
        "id/bannockpocatello",
        COUNTS_LEFT_OUT,
    ),
)
