# Copyright (c) 2026 nm_health contributors
"""Counties that share one of CDP's sites, mostly in Illinois: each inspection's violations, without an overall result."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

from nm_health.agencies import forms
from nm_health.agencies.cdp import SITE, US_DATE, Cells, Page, Session, button
from nm_health.agencies.collect import Row, Saver, SourceError, groups, saved_rows, slugged, text, us_day
from nm_health.agencies.forms import lines, words
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.statuses import NO_GRADE, status_table

LIST = "ILENVPBL/ESTABLISHMENT/ShowESTABLISHMENTTablePage.aspx"
PAGE = "100"
INSPECTIONS, CITED = "inspections", "violations"
ON = "Inspection Date"
PLACE, ADDRESS, KINDS = (
    "Establishment Number Name",
    "Establishment Address City / State / ZIP",
    "Inspection Type Establishment Type",
)
REPEAT, RISKY, OTHER = (
    "# Repeat Violations",
    "# Risk Factor Interventions2",
    "# Non-Compliant Good Retail Practices2",
)
COUNTED = (REPEAT, RISKY, OTHER)
CODE, ITEM = "Violation Code", "Description"
SANGAMON_CODE, SANGAMON_ITEM = "Violation Code Number", "Inspection Item Description"  # its own headings for them
SAME_AS = {SANGAMON_CODE: CODE, SANGAMON_ITEM: ITEM}
LAST_RISK_ITEM = 29  # the FDA's form, which they all use: items 1 to 29 are risk factors, the rest good practice
NO_RESULT = "No overall result given"
STATUSES = status_table({NO_RESULT: NO_GRADE})


@dataclass(frozen=True)
class County:
    """One county's part of the site."""

    key: str  # what the site calls the county in an address

    @property
    def path(self) -> str:
        """The county's list."""
        return f"{LIST}?ESTTST_CTY={self.key}"

    def fetch(self, saver: Saver, since: date) -> None:
        """Save a month at a time, so new inspections don't move the older ones between pages while we read."""
        today = today_utc().date()
        for first, last in _months(since, today):
            session = Session(saver)
            dates = {
                f"INSPECTION_DATE{end}Filter": day.strftime(US_DATE) for end, day in (("From", first), ("To", last))
            }
            page = session.press(session.open(self.path), "SearchButton1$_Button", dates)
            rows = self._month(session, page) if page.total else []
            saver.keep(json.dumps(rows).encode(), f"{INSPECTIONS}-{first}.json", page.url)

    def _month(self, session: Session, page: Page) -> list[Row]:
        page = session.press(page, "Pagination$_PageSizeButton", {"Pagination$_PageSize": PAGE})
        rows = self._rows(session, page)
        for _ in range(1, page.pages):
            page = session.press_picture(page, "Pagination$_NextPage")
            rows += self._rows(session, page)
        forms.expect_all(self.path, len(rows), page.total)
        return rows

    def _rows(self, session: Session, page: Page) -> list[Row]:
        listed = list(page.table(ON))
        for cells in listed:
            self._save_violations(session, page, cells)
        return [_row(cells) for cells in listed]

    def _save_violations(self, session: Session, page: Page, cells: Cells) -> None:
        """What was cited; not asked for when the county counts nothing."""
        row = _row(cells)
        if not any(row[count] for count in COUNTED):
            return

        def ask() -> list[Row]:
            shown = session.press_for(page, button(cells["View Inspections"]), ON, row[ON])
            return [
                {**{SAME_AS.get(h, h): words(cell) for h, cell in cited.items()}, "Key": _key(row), "Link": shown.url}
                for cited in _cited(shown)
            ]

        forms.once(session.saver, f"{CITED}-{_key(row)}.json", f"{SITE}/{self.path}", ask)

    def read(self, folder: Path) -> Iterator[Visit]:
        """One visit per inspection."""
        cited = groups(saved_rows(folder, CITED), "Key")
        rows = {_key(row): row for row in saved_rows(folder, INSPECTIONS)}
        yield from (_visit(row, key, cited.get((key,), []), f"{SITE}/{self.path}") for key, row in rows.items())


def _months(since: date, today: date) -> Iterator[tuple[date, date]]:
    """The first and last day of each month from one day to the other."""
    first = since
    while first <= today:
        next_month = (first.replace(day=1) + timedelta(days=31)).replace(day=1)
        yield first, min(next_month - timedelta(days=1), today)
        first = next_month


def _cited(page: Page) -> list[Cells]:
    """The violations on an inspection's page; the county counted some, so finding none means we misread it."""
    found = [cells for heading in (CODE, SANGAMON_CODE) for cells in page.table(heading)]
    if not found:
        msg = f"{page.url}: the county counts violations and none were found"
        raise SourceError(msg)
    return found


def _row(cells: Cells) -> Row:
    paired = {heading: lines(cells[heading]) for heading in (PLACE, ADDRESS)}
    kinds = lines(cells[KINDS]) if KINDS in cells else [""]  # Lee County doesn't say why it inspected
    return {**paired, KINDS: kinds, **{heading: words(cells[heading]) for heading in (ON, *COUNTED)}}


def _key(row: Row) -> str:
    """The list shows no number for an inspection, so all it does show."""
    number, kind = row[PLACE][0], row[KINDS][0]
    return f"{us_day(row, ON)}-{slugged(number, kind, *(row[count] or '0' for count in COUNTED))}"


def split_town(town: str) -> tuple[str, str]:
    """'ST LOUIS IL 62002' -> 'ST LOUIS', '62002'; some places have only a part of it."""
    before, _, last = f" {town}".rpartition(" ")
    rest, zip_code = (before, last) if last[:1].isdigit() else (f" {town}", "")
    city, _, state = rest.rpartition(" ")
    return (city if len(state) == len("IL") else rest).strip(), zip_code


def _visit(row: Row, key: str, cited: list[Row], page_url: str) -> Visit:
    number, *name = row[PLACE]
    *address, town = row[ADDRESS]
    city, zip_code = split_town(town)
    return Visit(
        id=key,
        place_id=number,
        name=" ".join(name),
        address=" ".join(address),
        city=city.title(),
        zip=zip_code,
        date=us_day(row, ON),
        kind=row[KINDS][0],
        result=NO_RESULT,
        link=text(cited[0], "Link") if cited else page_url,
        findings=tuple(_finding(v) for v in cited),
    )


def _finding(row: Row) -> Finding:
    code = text(row, CODE)
    return Finding(text(row, ITEM), code, text(row, "Comments"), serious=code.isdigit() and int(code) <= LAST_RISK_ITEM)


def _agency(slug: str, name: str, area: str, key: str, state: str = "IL") -> Agency:
    county = County(key)
    return Agency(
        id=slug,
        name=name,
        area=area,
        state=state,
        page_url=f"{SITE}/{county.path}",
        statuses=STATUSES,
        fetch=county.fetch,
        read=county.read,
        caution="The county publishes the violations found, with no overall result and no closures.",
    )


AGENCIES = (
    _agency(
        "delaware-county",
        "Delaware County Health Department",
        "Delaware County, Pennsylvania",
        "np3R3XE8q8w%3d",
        "PA",
    ),
    _agency("madison-county", "Madison County Health Department", "Madison County, Illinois", "%2b%2fDlrHDHYEY%3d"),
    _agency("mclean-county", "McLean County Health Department", "McLean County, Illinois", "a0ov9k8JLuw%3d"),
    _agency("st-clair-county", "St. Clair County Health Department", "St. Clair County, Illinois", "E%2bcnA1lR4lg%3d"),
    _agency("peoria-county", "Peoria City/County Health Department", "Peoria County, Illinois", "asgGk3ztR6c%3d"),
    _agency(
        "sangamon-county",
        "Sangamon County Department of Public Health",
        "Springfield and Sangamon County, Illinois",
        "sJRNEgWYzzs%3d",
    ),
    _agency("lee-county", "Lee County Health Department", "Lee County, Illinois", "773duOBtqQU%3d"),
)
