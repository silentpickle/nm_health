# Copyright (c) 2026 nm_health contributors
"""Philadelphia, Camden County and Fargo: a search lists places, and one page per place holds its inspections."""

import re
import sys
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, replace
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from lxml.html import HtmlElement

from nm_health.agencies import forms, philadelphia_form
from nm_health.agencies.collect import Row, Saver, SourceError, saved_rows, text, us_day
from nm_health.agencies.forms import Page, WrongPageError, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import FIXES_OWED, GOOD, NO_GRADE, Doors, Meaning, State, StatusTable, status_table
from nm_health.viewmodel import redact

PAUSE_SECONDS = 2.0  # the shared server answers 503 when asked too fast
US_DATE = "%m/%d/%Y"
PHILADELPHIA_MOST = 100  # its search stops here without saying so
FARGO_REPORT = "View Full Report"  # what the link to a report says
RISK_ITEMS = 29  # Fargo's report form: items up to here are foodborne illness risk factors
CHECKLIST_CELLS = 8  # number, IN, OUT, N/A, N/O, item, COS, R
RETAIL_CELLS = 5  # number, X when out, item, COS, R
# Philadelphia lists food carts as owner / business / vendor number.
VENDOR = re.compile(r"[V#]\W*\d{4,6}\b", re.IGNORECASE)
NUMBER_ONLY = re.compile(r"\W*(?:ID)?\W*V?\W*\d{4,6}\W*", re.IGNORECASE)
_NO_FIRM = r"(?!.*\b(?:inc|llc|corp|ltd|co)\b)"
PERSON = re.compile(rf"{_NO_FIRM}[^,&\d]+,\s*[^\W\d][^,&\d]*", re.IGNORECASE)  # "Last, First"
PEOPLE = re.compile(rf"{_NO_FIRM}[^,\d]+(?:,\s*[^\W\d][^,\d]*)+", re.IGNORECASE)  # "Last, First & First"
UNNAMED_CART = "Food cart"
OBSERVED_CELLS = 4  # number, code, observation, corrected by
PLACES, REPORTS, DAYS = "place", "report", "day"
MATCHED = re.compile(r"([\d,]+)\s+Facilities matched")
SHOWN = re.compile(r"Displaying results\s+(\d+)\s+\S\s+(\d+)\s+of")
ENTRY = "//a[b][starts-with(@href, 'estab.cfm?')]"
HEADING = "//b[contains(@style, 'font-size:14px')]"
REPORT_LINK = ".//a[contains(@href, '_report_') or contains(@href, '_paper_')]/@href"
CIRCLED = "border:solid"
NO_RESULT = "No overall result given"
UNGRADED = status_table({NO_RESULT: NO_GRADE})
# What New Jersey's words mean: https://www.law.cornell.edu/regulations/new-jersey/N-J-A-C-8-24-8-11
NEW_JERSEY = status_table(
    {
        "Satisfactory": GOOD,
        "Conditionally Satisfactory": FIXES_OWED,
        "Unsatisfactory": Meaning(State.FAILING, Doors.UNKNOWN),  # asked to stop; the word alone isn't a closure
        "No Posting": NO_GRADE,
        NO_RESULT: NO_GRADE,
    }
)
Session = forms.Session[Page]


def _query(url: str, key: str) -> str:
    return parse_qs(urlsplit(url).query).get(key, [""])[0]


def _after(element: HtmlElement, label: str) -> str:
    """What is printed right after the bold label inside the element."""
    found = element.xpath(f".//b[normalize-space()='{label}']")
    if not found:
        msg = f"a page has no {label!r} where one is expected"
        raise SourceError(msg)
    return " ".join((found[0].tail or "").split())


def _iso(printed: str) -> str:
    return us_day({"day": printed}, "day")


def _total(page: Page) -> int:
    found = MATCHED.search(page.tree.text_content())
    if not found:
        msg = "a search page doesn't say how many places matched"
        raise WrongPageError(msg)
    return int(found[1].replace(",", ""))


def _entry(link: HtmlElement, key: str) -> Row:
    """One place in the search's list: what follows its name, up to the next one."""
    about: list[HtmlElement] = []
    for node in link.itersiblings():
        if node.tag == "a":
            break
        about.append(node)
    dated = [a for node in about for a in node.iter("a") if "inspectionID=" in a.get("href", "")]
    if not dated:
        msg = f"{words(link)!r} is listed without its last inspection"
        raise SourceError(msg)
    types = [b for node in about for b in node.iter("b") if words(b) == "Permit Type:"]
    return {
        "Place": _query(link.get("href", ""), key),
        "Name": words(link),
        "Inspection": _query(dated[0].get("href", ""), "inspectionID"),
        "Last": _iso(words(dated[0])),
        "Type": " ".join((types[0].tail or "").split()) if types else "",
    }


def _expect_results(page: Page, day: date, start: int, key: str) -> None:
    """The page asked for: it starts where we asked, lists what it says, all inspected since the day."""
    if not _total(page):
        return
    shown = SHOWN.search(page.tree.text_content())
    listed = [_entry(link, key) for link in page.tree.xpath(ENTRY)]
    if not shown or int(shown[1]) != start or len(listed) != int(shown[2]) - start + 1:
        msg = f"search of {day}: asked for places from {start} and was shown something else"
        raise WrongPageError(msg)
    if any(row["Last"] < day.isoformat() for row in listed):
        msg = f"search of {day}: a place listed was last inspected before that day"
        raise WrongPageError(msg)


def _boxes(page: Page, label: str) -> list[HtmlElement]:
    """One box for each inspection: the block holding its date, with its heading and footer."""
    return [dated.getparent() for dated in page.tree.xpath(f"//div[b[normalize-space()='{label}']]")]


def _box_date(box: HtmlElement, label: str) -> str:
    return _iso(_after(box, label))


def _expect_place(page: Page, entry: Row, called: Callable[[str], str]) -> None:
    """The place listed: by its name, or by the inspection listed, as Philadelphia lists some under another name."""
    heading = [called(words(found)) for found in page.tree.xpath(HEADING)]
    inspections = {_query(str(link), "inspectionID") for link in page.tree.xpath(REPORT_LINK)}
    if heading != [entry["Name"]] and not (len(heading) == 1 and entry["Inspection"] in inspections):
        msg = f"asked for {entry['Name']!r} and was shown {heading}"
        raise WrongPageError(msg)


def _about(box: HtmlElement) -> Row:
    """The place as the box's heading prints it."""
    head, address = box.findall("div")[:2]
    printed = [" ".join(line.split()) for line in address.xpath("text()")]
    lines = [line for line in printed if line]
    if not lines:
        msg = f"{words(head)!r} is shown without an address"
        raise SourceError(msg)
    *street, last = lines
    city, _, state_zip = last.rpartition(",")
    zip_code = state_zip.split()[1:]
    return {"Name": words(head), "Address": " ".join(street), "City": city, "Zip": "".join(zip_code)}


def _report_id(box: HtmlElement) -> str:
    links = box.xpath(REPORT_LINK)
    number = _query(str(links[0]), "inspectionID") if links else ""
    if not number:
        msg = f"{words(box)[:80]!r}: an inspection without its report's number"
        raise SourceError(msg)
    return number


def without_owner(listed: str) -> str:
    """The business's own name, from a listing that may put its owner's before it."""
    parts = [part.strip() for part in listed.split("/") if part.strip()]
    named = [part for part in parts if not NUMBER_ONLY.fullmatch(part)]
    numbered = VENDOR.search(listed) or len(named) < len(parts)
    if len(named) <= 1:
        return _without_person(listed) if numbered else listed
    listed_first = named[0] if numbered or PEOPLE.fullmatch(named[0]) else None
    owner = next((part for part in named if PERSON.fullmatch(part)), listed_first)
    if owner is None:
        return listed
    parts.remove(owner)
    return " / ".join(parts)


def _without_person(listed: str) -> str:
    """A cart listed under a person alone is shown by its number."""
    name = VENDOR.sub("", listed.partition("/")[0]).strip(" #-")
    if not PERSON.fullmatch(name):
        return listed
    return f"{UNNAMED_CART} {listed.replace(name, '').strip(' /')}"


def _philadelphia_finding(printed: str) -> Finding:
    """'45 Dirty machine.' is the form's item number, then what the inspector wrote."""
    number, _, note = printed.partition(" ")
    if not number.isdigit():
        return Finding("Note", note=redact(printed))
    named = philadelphia_form.item_name(number)
    return Finding(named, number, redact(note), int(number) <= philadelphia_form.RISK_ITEMS)


def _philadelphia_row(box: HtmlElement) -> Row | None:
    """A food inspection; None for child care, which the site files under its own report (EE)."""
    links = box.xpath(REPORT_LINK)
    template = str(links[0]).partition("/_templates/")[2].split("/")[1:2] if links else []
    if template == ["EE"]:
        return None
    if template != ["RetailFood"]:
        msg = f"an inspection with an unknown kind of report: {template}"
        raise SourceError(msg)
    printed = (words(item) for item in box.xpath("div[contains(@style, '#EFEFEF;padding:5px')]"))
    findings = [_philadelphia_finding(item) for item in printed if item]
    return {"Id": _report_id(box), "Result": NO_RESULT, "Findings": [asdict(f) for f in findings]}


def _observed_text(block: HtmlElement) -> str:
    """What follows the bold word Violation, up to the hidden description of the rule."""
    said = block.xpath("b[normalize-space()='Violation']")
    if not said:
        return ""
    parts = [said[0].tail or ""]
    for node in said[0].itersiblings():
        if node.tag == "div":
            break
        parts.append(f"{node.text_content()} {node.tail or ''}")
    return redact(" ".join(" ".join(parts).split()))


def _camden_finding(number: HtmlElement) -> Finding:
    """One item; now and then the inspector wrote nothing under it."""
    item = " ".join((number.tail or "").lstrip(". ").split())
    details = number.xpath("following-sibling::*[1][self::div]")
    if not details:
        return Finding(item, words(number))
    [block] = details
    described = block.xpath(".//b[contains(., 'Description:')]")
    code = words(described[0]).removesuffix("Description:").strip() if described else words(number)
    return Finding(item, code, _observed_text(block))


def _camden_row(box: HtmlElement) -> Row:
    [content] = box.xpath("div[b[normalize-space()='Date:']]")
    numbered = [b for b in content.findall("b") if words(b).isdigit()]
    cited = [block for b in numbered for block in b.xpath("following-sibling::*[1][self::div]")]
    ruled = content.xpath("div[b[normalize-space()='Violation Code:']]")
    if not all((b.tail or "").strip(". \n") for b in numbered) or not set(ruled) <= set(cited):
        msg = f"{words(box)[:80]!r}: {len(numbered)} items cited, {len(cited)} with their details, {len(ruled)} rules"
        raise SourceError(msg)
    findings = dict.fromkeys(map(_camden_finding, numbered))  # the site prints some twice
    result = _after(box, "Inspection Rating:") or NO_RESULT
    return {"Id": _report_id(box), "Result": result, "Findings": [asdict(f) for f in findings]}


def _fargo_row(box: HtmlElement) -> Row | None:
    """The list of violations is on the report's own page; an inspection offered without a report is left out."""
    if FARGO_REPORT not in words(box):
        sys.stderr.write(f"fargo: {words(box)!r} has no report; left out\n")
        return None
    return {"Id": _report_id(box), "Result": NO_RESULT, "Kind": _after(box, "Inspection Type:")}


def _labelled_cell(page: Page, label: str) -> str:
    """The text under a bold label in its own cell of the report."""
    cells = page.tree.xpath(f"//td[strong[normalize-space()='{label}']]")
    return words(cells[0]).removeprefix(label).strip() if cells else ""


def _beside(page: Page, label: str) -> str:
    """The text in the cell after the one with the bold label."""
    cells = page.tree.xpath(f"//td[strong[normalize-space()='{label}']]/following-sibling::td[1]")
    return words(cells[0]) if cells else ""


def _expect_report(page: Page, row: Row) -> None:
    name, day = _labelled_cell(page, "Establishment"), _beside(page, "Date")
    if name.casefold() != row["Name"].casefold() or not day or _iso(day) != row["Date"]:
        msg = f"asked for the report of {row['Name']!r} on {row['Date']} and was shown {name!r}, {day!r}"
        raise WrongPageError(msg)


def _circled_out(cells: list[HtmlElement]) -> bool:
    spans = (span for cell in cells for span in cell.iterchildren("span"))
    return any(words(span) == "OUT" and CIRCLED in span.get("style", "") for span in spans)


def _retail_out(cells: list[HtmlElement]) -> bool:
    return words(cells[1]) == "X"


# for each shape of checklist row: which cell names the item, and how a row says it is out of compliance
CHECKLIST: dict[int, tuple[int, Callable[[list[HtmlElement]], bool]]] = {
    CHECKLIST_CELLS: (5, _circled_out),
    RETAIL_CELLS: (2, _retail_out),
}


def _checklist(page: Page) -> tuple[dict[str, str], list[str]]:
    """The form's items by number, and the numbers marked out of compliance."""
    items: dict[str, str] = {}
    out: list[str] = []
    for row in page.tree.iter("tr"):
        cells = row.findall("td")
        shape = CHECKLIST.get(len(cells))
        if not shape or not words(cells[0]).isdigit():
            continue
        named, marked = shape
        items[words(cells[0])] = words(cells[named])
        out += [words(cells[0])] if marked(cells) else []
    return items, out


def _observations(page: Page) -> list[tuple[str, str, str]]:
    """Each observation's item number, code section and words."""
    heading = page.tree.xpath("//h3[contains(., 'OBSERVATIONS AND CORRECTIVE')]/ancestor::table[1]")
    if not heading:
        msg = "a report has no list of observations"
        raise SourceError(msg)
    rows = (row.findall("td") for row in heading[0].xpath("following::tr"))
    return [
        (words(cells[0]), words(cells[1]), words(cells[2]))
        for cells in rows
        if len(cells) == OBSERVED_CELLS and words(cells[0]).isdigit()
    ]


def _expect_marks(page: Page, items: dict[str, str], out: list[str], cited: list[str]) -> None:
    """The report counts its risk factor violations; we must have found as many, and know every item cited."""
    if not items or not set(cited) <= set(items):
        msg = "a report's checklist doesn't have the items its observations name"
        raise SourceError(msg)
    printed = _beside_violations(page)
    found = sum(int(number) <= RISK_ITEMS for number in out)
    if printed != str(found):
        msg = f"a report counts {printed!r} risk factor violations and we read {found}"
        raise SourceError(msg)


def _beside_violations(page: Page) -> str:
    label = "No. of Risk Factor/Intervention Violations"
    cells = page.tree.xpath(f"//td[strong[normalize-space()='{label}']]/following-sibling::td[1]")
    return words(cells[0]) if cells else ""


def _report_findings(page: Page) -> list[Finding]:
    """What the inspector wrote, and any item marked out without a word."""
    items, out = _checklist(page)
    observed = _observations(page)
    cited = [number for number, _, _ in observed]
    _expect_marks(page, items, out, cited)
    silent = [(number, "", "") for number in out if number not in cited]
    return [
        Finding(items[number], code or number, redact(note), int(number) <= RISK_ITEMS)
        for number, code, note in [*observed, *silent]
    ]


@dataclass(frozen=True)
class Site:
    """One agency's copy of the software, and where it differs."""

    url: str  # the folder its pages are in
    statuses: StatusTable
    asked: tuple[tuple[str, str], ...]  # the search's fields besides the days
    key: str  # what its addresses call a place's number
    label: str  # what its place page calls an inspection's date
    row: Callable[[HtmlElement], Row | None]  # one inspection's box, or None to leave it out
    most: int = 0  # the search finds no more than this and doesn't say when there were more
    typed: bool = False  # the list names each place's kind of permit, which may not be food
    reports: bool = False  # violations are on a separate report page
    called: Callable[[str], str] = str  # the name to keep for a place, from the one listed
    by_inspection: bool = False  # the place page's address also names an inspection

    def fetch(self, saver: Saver, since: date) -> None:
        """Search each day, then ask once for each place found, under the newest day it was found on."""
        session = Session(replace(saver, pause_seconds=PAUSE_SECONDS), saver.user_agent, Page)
        places: dict[str, Row] = {}
        for passed in range((today_utc().date() - since).days + 1):
            day = since + timedelta(days=passed)
            places.update({row["Place"]: {**row, "Day": day.isoformat()} for row in self._day(session, day)})
        for entry in places.values():
            self._place(session, entry, since)

    def _day(self, session: Session, day: date) -> list[Row]:
        """The day's food places. The name has today's date, so only a fetch stopped today skips asking."""
        name = f"{DAYS}-{day}-asked-{today_utc().date()}.json"
        return forms.once(session.saver, name, f"{self.url}/", lambda: self._food(session, day))

    def _food(self, session: Session, day: date) -> list[Row]:
        total, rows = self._search(session, day, {})
        if self.most and total >= self.most:
            rows = self._by_type(session, day)
        return [{**row, "Name": self.called(row["Name"])} for row in rows if self._is_food(row)]

    def _is_food(self, row: Row) -> bool:
        if not self.typed:
            return True
        if not row["Type"]:
            msg = f"{row['Name']!r} is listed without a kind of permit"
            raise SourceError(msg)
        return "food" in row["Type"].casefold()

    def _search(self, session: Session, day: date, chosen: dict[str, str]) -> tuple[int, list[Row]]:
        """How many places matched, and all of them unless that reaches the limit."""
        first = self._results(session, day, chosen, 1)
        total = _total(first)
        if self.most and total >= self.most:
            return total, []
        rows = [_entry(link, self.key) for link in first.tree.xpath(ENTRY)]
        while len(rows) < total:
            page = self._results(session, day, chosen, len(rows) + 1)
            rows += [_entry(link, self.key) for link in page.tree.xpath(ENTRY)]
        forms.expect_all(f"{self.url} on {day}", len({row["Place"] for row in rows}), total)
        return total, rows

    def _results(self, session: Session, day: date, chosen: dict[str, str], start: int) -> Page:
        days = {"sd": day.strftime(US_DATE), "ed": day.strftime(US_DATE), "dtRng": "YES"}
        turned = {"start": str(start)} if start > 1 else {}
        asked = {**turned, "1": "1", **days, "pre": "similar", **dict(self.asked), **chosen}
        url = f"{self.url}/search.cfm?{urlencode(asked, safe='/')}"
        return session.ask(url, check=lambda page: _expect_results(page, day, start, self.key))

    def _by_type(self, session: Session, day: date) -> list[Row]:
        """A day too big for one search, asked again for each kind of facility the form offers."""
        rows: dict[str, Row] = {}
        for kind in self._types(session):
            total, found = self._search(session, day, {"facType": kind})
            if total >= self.most:
                msg = f"{day}: facility type {kind} alone reaches the search's limit of {self.most}"
                raise SourceError(msg)
            rows.update({row["Place"]: row for row in found})
        if len(rows) < self.most:
            msg = f"{day}: the facility types hold {len(rows)} places, but all together at least {self.most}"
            raise SourceError(msg)
        return list(rows.values())

    def _types(self, session: Session) -> list[str]:
        form = session.ask(f"{self.url}/")
        kinds = [str(value) for value in form.tree.xpath("//select[@name='facType']/option/@value")]
        if not kinds:
            msg = f"{self.url}: the form offers no facility types to split a day by"
            raise SourceError(msg)
        return [kind for kind in kinds if kind != "Any"]

    def _place_url(self, entry: Row) -> str:
        asked = {self.key: entry["Place"]}
        if self.by_inspection:
            asked["inspectionID"] = entry["Inspection"]
        return f"{self.url}/estab.cfm?{urlencode(asked)}"

    def _place(self, session: Session, entry: Row, since: date) -> None:
        url = self._place_url(entry)
        name = f"{PLACES}-{entry['Place']}-{entry['Day']}.json"
        rows = forms.once_shown(
            session.saver,
            name,
            url,
            lambda: self._inspections(session, url, entry, since),
            lambda found: entry["Day"] in {row["Date"] for row in found},
        )
        if self.reports:
            for row in rows:
                _carry_report(session.saver, url, row)

    def _inspections(self, session: Session, url: str, entry: Row, since: date) -> list[Row]:
        page = session.ask(url, check=lambda shown: _expect_place(shown, entry, self.called))
        rows: list[Row] = []
        for box in _boxes(page, self.label):
            found = self.row(box)
            if found is None:
                continue
            about = {"Place": entry["Place"], "Date": _box_date(box, self.label), "Link": url}
            place = _about(box)
            row = {**about, **place, "Name": self.called(place["Name"]), **found}
            rows.append(row)
            if self.reports and row["Date"] >= since.isoformat():
                self._report(session, url, box, row)
        return rows

    def _report(self, session: Session, url: str, box: HtmlElement, row: Row) -> None:
        """Ask by the page's own link, which carries sign-in details; only the place's address is saved."""
        link = urljoin(url, str(box.xpath(REPORT_LINK)[0]))

        def ask() -> list[Row]:
            page = session.ask(link, check=lambda shown: _expect_report(shown, row))
            return [{"Id": row["Id"], "Findings": [asdict(f) for f in _report_findings(page)]}]

        forms.once(session.saver, f"{REPORTS}-{row['Id']}.json", url, ask)

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per inspection; where violations are in reports, only the inspections whose report we have."""
        reports = {row["Id"]: row["Findings"] for row in saved_rows(folder, REPORTS)}
        rows = {row["Id"]: row for row in saved_rows(folder, PLACES)}
        for number, row in rows.items():
            cited = reports.get(number) if self.reports else row["Findings"]
            if cited is not None:
                yield _visit(row, cited)


def _carry_report(saver: Saver, url: str, row: Row) -> None:
    """Copy an earlier fetch's report into this one, when the place's page was not asked for again."""
    name = f"{REPORTS}-{row['Id']}.json"
    if not (saver.folder / f"{name}.gz").exists():
        saver.reuse(url, name)


def _visit(row: Row, cited: list[Row]) -> Visit:
    return Visit(
        id=text(row, "Id"),
        place_id=text(row, "Place"),
        name=text(row, "Name"),
        address=text(row, "Address"),
        city=text(row, "City"),
        zip=text(row, "Zip"),
        date=text(row, "Date"),
        kind=text(row, "Kind"),
        result=text(row, "Result"),
        link=text(row, "Link"),
        findings=tuple(Finding(**finding) for finding in cited),
    )


def _asked(field: str, count: int, *more: tuple[str, str]) -> tuple[tuple[str, str], ...]:
    """The search form's empty keyword boxes and what they would search, then the site's own fields."""
    keywords = tuple((f"kw{n}", "") for n in range(1, count + 1))
    searched = tuple((f"rel{n}", field) for n in range(1, count + 1))
    return (*keywords, *searched, *more)


def _agency(slug: str, covers: tuple[str, str], name: str, site: Site, caution: str) -> Agency:
    area, state = covers
    return Agency(
        id=slug,
        name=name,
        area=area,
        state=state,
        page_url=f"{site.url}/",
        statuses=site.statuses,
        fetch=site.fetch,
        read=site.read,
        caution=caution,
    )


PHILADELPHIA = Site(
    "https://philadelphia-pa.healthinspections.us/philadelphia",
    UNGRADED,
    _asked("F.organization_facility", 2, ("zc", ""), ("facType", "Any"), ("subType", "Any")),
    key="facilityID",
    label="Inspection Date:",
    row=_philadelphia_row,
    most=PHILADELPHIA_MOST,
    called=without_owner,
)
CAMDEN = Site(
    "https://camden-nj.healthinspections.us/camden",
    NEW_JERSEY,
    _asked("N.facilityName", 3, ("mn", "")),
    key="permitID",
    label="Date:",
    row=_camden_row,
    typed=True,
    by_inspection=True,
)
FARGO = Site(
    "https://fargo-nd.healthinspections.us/fargo",
    UNGRADED,
    _asked("F.organization_establishment", 3, ("zc", "")),
    key="permitID",
    label="Date:",
    row=_fargo_row,
    typed=True,
    reports=True,
)

AGENCIES = (
    _agency(
        "philadelphia",
        ("Philadelphia", "PA"),
        "Philadelphia Department of Public Health",
        PHILADELPHIA,
        "The city publishes the inspector's notes for each item of its report form, with no overall result. It doesn't "
        "mark closures: a note may tell of one, often of part of a place.",
    ),
    _agency(
        "camden-county",
        ("Camden County, New Jersey", "NJ"),
        "Camden County Department of Health and Human Services",
        CAMDEN,
        "Conditionally Satisfactory means violations to fix and another inspection; Unsatisfactory means the health "
        "officer asks the place to stop operating until it is fixed. The data doesn't say whether it did.",
    ),
    _agency(
        "fargo",
        ("Fargo, West Fargo and nearby", "ND"),
        "Fargo Cass Public Health",
        FARGO,
        "Each inspection report lists what was found, with no overall result. It doesn't mark closures.",
    ),
)
