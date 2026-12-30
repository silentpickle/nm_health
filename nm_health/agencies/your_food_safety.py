# Copyright (c) 2026 nm_health contributors
"""Ohio health districts on yourfoodsafety.com: each month's list of places, their inspections, then each one."""

import calendar
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cached_property
from pathlib import Path
from urllib.parse import unquote_plus

import lxml.html
from lxml.html import HtmlElement

from nm_health.agencies import forms
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, slugged, us_day
from nm_health.agencies.forms import WrongPageError, lines, words
from nm_health.agencies.record import Agency, Finding, Visit, always, never
from nm_health.feed import today_utc
from nm_health.statuses import NO_GRADE, status_table
from nm_health.viewmodel import redact

SITE = "https://www.yourfoodsafety.com"
PAUSE_SECONDS = 2.0
HISTORY_START = "2019-01-01"  # the site says it shows data since then
SETTLED_DAYS = 60  # after this long, a month's inspections are taken to be all entered
NO_RESULT = "No overall result given"
NONE_FOUND = "No Results Found..."  # also left in replies that did find something
STATUSES = status_table({NO_RESULT: NO_GRADE})
LINE_END, FIELD_END = "<!--LINE-->", "<!--FIELD-->"
RECORD_PARTS = 4  # UPDATE, the box it fills, HTML, the content
LISTS, PLACES, INSPECTIONS = "list", "place", "inspection"
PLACE_TYPE = re.compile(r"cEntityType=(\w+)")
PLACE_GUID = re.compile(r"cEntityGUID='([\w-]+)'")
PLACE_NUMBER = re.compile(r"cEntityCNO='(\d+)'")
INSPECTION_GUID = re.compile(r"pcInspectionGUID='([\w-]+)'")
INSPECTION_TABLE = re.compile(r"pcInspectionTable='(\w+)'")
CITY_LINE = re.compile(r"^(.*), (?:[A-Z]{2} ?)?([\d-]*)$")  # a few leave the state out
KIND_NOTE = re.compile(r"^\(\w+\)$")  # "(Mobile)" or "(Vending)" under the name
HISTORY_CELLS = 3  # date, a gap, type
LISTED_CODE = re.compile(r"^(\*?)(\d\d\.[\dA-Z]*)\.([A-Z]*)$")  # "*04.5.A"; any part may be blank: "02.G.", "20.."
DASHES = re.compile(r"^(?:- )+-?$")
CRITICAL_LINE = "*CRITICAL VIOLATION*"


class Page(forms.Page):
    """One answer from the site: records that each fill a box of its page, among lines left in for debugging."""

    @cached_property
    def records(self) -> list[list[str]]:
        """Every record, as its fields."""
        return [line.split(FIELD_END) for line in self.body.decode("utf-8", "replace").split(LINE_END)]

    def sent(self, box: str) -> list[str]:
        """What the records put in the box."""
        return [record[3] for record in self.records if len(record) >= RECORD_PARTS and record[1] == box]

    def content(self, box: str, start: str) -> HtmlElement:
        """The one fragment for the box that begins with `start`."""
        found = [sent for sent in self.sent(box) if sent.startswith(start)]
        if len(found) != 1:
            msg = f"{self.url}: {len(found)} answers for {box}, not 1"
            raise SourceError(msg)
        return lxml.html.fragment_fromstring(found[0], create_parent="div")


Session = forms.Session[Page]


@dataclass(frozen=True)
class County:
    """One health district's copy of the site."""

    slug: str
    temporary: bool  # whether its search offers temporary food stands

    @property
    def page_url(self) -> str:
        """The county's search page, the only address a person can open."""
        return f"{SITE}/{self.slug}/"

    @property
    def service_url(self) -> str:
        """Where the page's buttons send their questions."""
        return f"{self.page_url}YourFoodSafetyServices.php"

    def fetch(self, saver: Saver, since: date) -> None:
        """Save each month's list, then each listed place's inspections, then each inspection since the date."""
        saver.pause_seconds = PAUSE_SECONDS
        session = Session(saver, saver.user_agent, Page)
        today = today_utc().date()
        places: dict[str, tuple[Row, date]] = {}
        for month in _months(since, today):
            places.update({row["Place"]: (row, month) for row in self._month(session, month, today)})
        for row, month in places.values():
            self._place(session, row, month, since)

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per saved inspection."""
        places = {row["Place"]: row for row in saved_rows(folder, LISTS)}
        for row in saved_rows(folder, INSPECTIONS):
            yield _visit(row, places[row["Place"]], self.page_url)

    def _ask(self, session: Session, function: str, fields: Mapping[str, str]) -> Page:
        return session.ask(self.service_url, {"Remote": "1", "FunctionName": function, **fields, "EndRequest": "1"})

    def _month(self, session: Session, month: date, today: date) -> list[Row]:
        """The places inspected in a month, asked again on a later day."""
        last = month.replace(day=calendar.monthrange(month.year, month.month)[1])
        name = f"{LISTS}-{month:%Y-%m}-asked-{today}.json"

        def ask() -> list[Row]:
            return self._listed(session, month, min(last, today))

        return forms.once(session.saver, name, self.service_url, ask)

    def _listed(self, session: Session, first: date, last: date) -> list[Row]:
        shown = dict.fromkeys(("plShowFRF", "plShowFSV", "plShowFSM", "plShowInspectionOnly"), "true")
        blank = dict.fromkeys(("pcSearchName", "pcAddressedAsked", "pcCityAsked", "pcStateAsked", "pcZipAsked"), "")
        dates = {"pcShowInspectionOnlyStartDate": str(first), "pcShowInspectionOnlyEndDate": str(last)}
        fields = {**blank, **shown, "plShowFST": str(self.temporary).lower(), **dates}
        return _places(self._ask(session, "SearchForPlaces", fields).content("AsideContent", "<table"))

    def _place(self, session: Session, place: Row, month: date, since: date) -> None:
        """A place's inspections are asked for once for its last listed month, daily while that month is recent."""
        today = today_utc().date()
        name = f"{PLACES}-{place['Place']}-{month:%Y-%m}"
        if month > today - timedelta(days=SETTLED_DAYS):
            name = f"{name}-asked-{today}"

        def ask() -> list[Row]:
            return self._history(session, place, today)

        def shown(rows: list[Row]) -> bool:
            return any(row["Date"].startswith(f"{month:%Y-%m}") for row in rows)

        for listed in forms.once_shown(session.saver, f"{name}.json", self.service_url, ask, shown):
            if listed["Date"] >= since.isoformat():
                self._inspection(session, place, listed)

    def _history(self, session: Session, place: Row, today: date) -> list[Row]:
        fields = {
            "cEntityType": place["Type"],
            "cEntityGUID": place["GUID"],
            "cEntityCNO": place["Number"],
            "pcEntityName": place["Name"],
            "pcStartDate": HISTORY_START,
            "pcEndDate": str(today),
        }
        page = self._ask(session, "SearchForInspections", fields)
        if page.sent("InspectionContent") == [NONE_FOUND]:
            return []
        content = page.content("InspectionContent", "<p>")
        _expect_name(content.findtext("p/b"), place)
        return _history(content, place)

    def _inspection(self, session: Session, place: Row, listed: Row) -> None:
        number = listed["Inspection"]

        def ask() -> list[Row]:
            fields = {"pcInspectionGUID": number, "pcInspectionTable": listed["Table"], "pcEntityName": place["Name"]}
            content = self._ask(session, "InspectionDetails", fields).content("InspectionDetailsContent", "<div")
            return [_inspection(content, place, listed)]

        forms.once(session.saver, f"{INSPECTIONS}-{number}.json", self.service_url, ask)


def _months(since: date, today: date) -> Iterator[date]:
    """The first day of each month from since's to today's."""
    month = since.replace(day=1)
    while month <= today:
        yield month
        month = (month + timedelta(days=31)).replace(day=1)


def _match(pattern: re.Pattern[str], text: str) -> str:
    found = pattern.search(text)
    if found is None:
        msg = f"the site's link has no {pattern.pattern}"
        raise SourceError(msg)
    return found[1]


def _places(content: HtmlElement) -> list[Row]:
    """Each place of the list: a row with its link, then rows with its kind, street and town."""
    groups: list[tuple[HtmlElement, list[str]]] = []
    for row in content.xpath("./table/tr"):
        link = row.find(".//a")
        if link is not None:
            groups.append((link, []))
            continue
        printed = words(row)
        if printed and not groups:
            msg = f"a list line before any place: {printed!r}"
            raise SourceError(msg)
        if printed:
            groups[-1][1].append(printed)
    return [_place(link, printed) for link, printed in groups]


def _place(link: HtmlElement, printed: list[str]) -> Row:
    asked = link.get("onclick", "")
    kind, number = _match(PLACE_TYPE, asked), _match(PLACE_NUMBER, asked)
    address = [line for line in printed if not KIND_NOTE.match(line)]
    town = CITY_LINE.match(address[-1]) if address else None
    return {
        "Place": f"{kind.lower()}-{number}",
        "Type": kind,
        "Number": number,
        "GUID": _match(PLACE_GUID, asked),
        "Name": words(link),
        "Street": " ".join(address[:-1] if town else address),
        "City": town[1] if town else "",
        "Zip": town[2] if town else "",
    }


def _expect_name(shown: str | None, place: Row) -> None:
    if " ".join((shown or "").split()) != place["Name"]:
        msg = f"asked for {place['Name']!r} and was shown {shown!r}"
        raise WrongPageError(msg)


def _history(content: HtmlElement, place: Row) -> list[Row]:
    rows = content.xpath(".//table/tr[td]")
    return [_past(row, place) for row in rows]


def _past(row: HtmlElement, place: Row) -> Row:
    cells = row.findall("td")
    link = row.find(".//a")
    if link is None or len(cells) != HISTORY_CELLS:
        msg = f"{place['Name']}: a line of the history that isn't an inspection: {words(row)!r}"
        raise SourceError(msg)
    asked = unquote_plus(link.get("onclick", ""))
    return {
        "Inspection": _match(INSPECTION_GUID, asked),
        "Table": _match(INSPECTION_TABLE, asked),
        "Place": place["Place"],
        "Date": us_day({"Date": words(link)}, "Date"),
        "Kind": words(cells[-1]),
    }


def _facts(printed: list[str]) -> dict[str, str]:
    """The labelled lines above the comments."""
    return {label: value.strip() for label, _, value in (line.partition(":") for line in printed)}


def _expect_inspection(content: HtmlElement, facts: Mapping[str, str], place: Row, listed: Row) -> None:
    name = content.find(".//strong")
    _expect_name(None if name is None else name.text_content(), place)
    day = us_day(dict(facts), "Date")
    if day != listed["Date"]:
        msg = f"{place['Name']}: asked for the inspection of {listed['Date']} and was shown {day!r}"
        raise WrongPageError(msg)


def _inspection(content: HtmlElement, place: Row, listed: Row) -> Row:
    """What was cited, without the inspector's general comments."""
    boxes = content.xpath("./div[div]")
    if not boxes:
        msg = f"{place['Name']}: an inspection without its comments box"
        raise SourceError(msg)
    box = boxes[-1]
    above = lines(content)
    facts = _facts(above[: above.index("Comments:")] if "Comments:" in above else above)
    _expect_inspection(content, facts, place, listed)
    return {**listed, "Findings": _findings(facts, _blocks(lines(box[0])), place["Name"])}


def _blocks(printed: list[str]) -> list[list[str]]:
    """The comments, cut at the lines of dashes."""
    blocks: list[list[str]] = [[]]
    for line in printed:
        if DASHES.match(line):
            blocks.append([])
            continue
        blocks[-1].append(line)
    return blocks


def _findings(facts: Mapping[str, str], blocks: list[list[str]], name: str) -> list[Row]:
    """One finding per listed item, checked against the counts the page prints."""
    codes = [code.strip() for code in facts.get("Violation List", "").split(",") if code.strip()]
    critical = sum(code.startswith("*") for code in codes)
    counted = (facts.get("Number of Violations"), facts.get("Number of Critical Violations"))
    if counted != (str(len(codes)), str(critical)):
        msg = f"{name}: listed {len(codes)} violations, {critical} critical, and the page counts {counted}"
        raise SourceError(msg)
    unused = list(blocks)
    return [_finding(code, unused, name) for code in codes]


def _cites(line: str, ending: str) -> bool:
    """Whether a line is only the rule with this number: "3717-1-04.5(A)", or "VR01.()" for a variance."""
    return line.endswith(ending) and " " not in line and not line.removesuffix(ending)[-1:].isdigit()


def _finding(listed: str, unused: list[list[str]], name: str) -> Row:
    """The item's block of the comments: its rule number, what the rule is about, then the inspector's note."""
    parts = LISTED_CODE.match(listed)
    if parts is None:
        msg = f"{name}: a violation numbered {listed!r}"
        raise SourceError(msg)
    ending = f"{parts[2]}({parts[3]})"
    for block in unused:
        cited = [line for line in block if line != CRITICAL_LINE]
        if len(cited) > 1 and _cites(cited[0], ending):
            unused.remove(block)
            note = redact(" ".join(cited[2:]))
            return {"Code": cited[0], "Text": cited[1], "Note": note, "Serious": bool(parts[1])}
    msg = f"{name}: no comment block for violation {listed!r}"
    raise SourceError(msg)


def _visit(row: Row, place: Row, link: str) -> Visit:
    return Visit(
        id=slugged(row["Inspection"]),
        place_id=row["Place"],
        name=place["Name"],
        address=place["Street"],
        city=place["City"],
        zip=place["Zip"],
        date=row["Date"],
        kind=row["Kind"],
        result=NO_RESULT,
        link=link,
        findings=tuple(Finding(f["Text"], f["Code"], f["Note"], f["Serious"]) for f in row["Findings"]),
    )


def _agency(agency_id: str, county: County, area: str, name: str, rolls_off: Callable[[Visit], bool] = never) -> Agency:
    return Agency(
        id=agency_id,
        name=name,
        area=area,
        state="OH",
        page_url=county.page_url,
        statuses=STATUSES,
        fetch=county.fetch,
        read=county.read,
        rolls_off=rolls_off,
        caution=(
            "The district publishes what each inspection cited, with no overall result, and closures aren't marked. "
            "Its links open the district's search page, not the one inspection."
        ),
    )


AGENCIES = (
    _agency(
        "mahoning-county",
        County("mahoning", temporary=True),
        "Mahoning County (Youngstown), Ohio",
        "Mahoning County District Board of Health",
        rolls_off=always,  # it shows about six months
    ),
    _agency(
        "greene-county-oh",
        County("greene", temporary=False),
        "Greene County, Ohio",
        "Greene County Public Health",
    ),
)
