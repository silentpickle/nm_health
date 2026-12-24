# Copyright (c) 2026 nm_health contributors
"""What the site shows, as plain values: places, strip cells, coverage and pest lines, and the week's inspections.

Statuses are always the city's own words. Nothing here infers a clean record from what an inspection did not cite, and
the only durations are between two inspections on record (a closure and the inspection that reopened the place). Every inspector text the site publishes passes through `redact` (email addresses and phone numbers).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta

from nm_health.identity import also_printed, group, journal_printed, title
from nm_health.model import Inspection, NewsSource, Violation
from nm_health.rebuild import LAYOUT_UNREADABLE, Report
from nm_health.settings import DEFAULT_STRIP_WEEKS
from nm_health.signals import (
    ALL_PESTS,
    HEADLINE_PESTS,
    ClosedSpell,
    Episode,
    chronological,
    cleared_on,
    closed_spells,
    closure_episodes,
    is_closed,
    is_follow_up,
    is_open,
    is_red,
    standing,
)
from nm_health.statuses import ALBUQUERQUE, State, meaning

WEEKS = DEFAULT_STRIP_WEEKS  # strip span when the caller names none; the site passes settings.strip_weeks
DAYS_PER_WEEK = 7
WEEK_SPAN_DAYS = 6  # "this week" is the newest inspection date and the six days before it
MONTH_SPAN_DAYS = 29  # "last month" is the newest inspection date and the 29 days before it: 30 days
ARIA_LIST_MAX = 8  # dated statuses spelled out in a strip's accessible name
RECENT_MAX = 3  # dated statuses in a row's phone-width text list
QUOTE_CHARS = 180  # an observation quoted without labelled fields is cut at this length, on a word
# Month-name spacing for a WEEKS-wide strip; scaled to the strip's width in weeks (columns get wider as weeks drop).
MONTH_TICK_LEAD = 3  # no month name over the first columns: it would hang off the left edge
MONTH_TICK_EVERY = 3  # every third month name stays visible on phones
RED_GROUP = "Closure or unsatisfactory"
CLOSED_GROUP = "Closed"
UNSATISFACTORY_GROUP = "Unsatisfactory"
REDACTED_EMAIL = "[email removed]"
REDACTED_PHONE = "[phone removed]"
ELLIPSIS = "\u2026"
MIDDOT = "\u00b7"
RIGHT_ARROW = "\u2192"
FEED_TIME_FORMAT = "%H:%M"
SYNTHETIC_ID_PREFIX = "legacy-"  # made up by legacy_parser; meaningless to readers

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# An area code in parentheses or followed by a separator. Run together with the next three digits ("408555-0100") it
# counts only on its own and when both could be a phone's, so inspection IDs ("RT-FOODEST-102027-2026") never match.
PHONE = re.compile(
    r"\(\d{3}\)\s?\d{7}\b|(?:\(\d{3}\)[-.\s]?\d{3}|\b\d{3}[-. ]\d{3}|(?<![\w-])[2-9]\d{2}[2-9]\d{2})[-. ]\d{4}\b",
)
QUOTE_LABELS = ("Pest Type", "Pest Condition", "Number of Pests Present", "Location")
QUOTE_INSTRUCTION = re.compile(r"\s+(?:instructed|instruct|advised|discussed)\b.*$", re.IGNORECASE)
# Where the form's stock sentence ends and the labelled fields (shown separately) begin.
LEAD_END = re.compile(r"\s(?:Location|Pest Type|Food Items|Equipment Type|Type of Equipment):")

PEST_LABEL = {
    "roaches": "Roaches",
    "rodents": "Rodents",
    "flies": "Flies",
    "other_pests": "Other pests",
    "pests_unspecified": "Pests, type not stated",
}
STATE_LABEL = {"live": "live", "dead": "dead", "droppings": "droppings", "not_stated": "condition not stated"}
TAG_LABEL = {
    **PEST_LABEL,
    "pest_control": "Pest control",
    "employee_items": "Employee items",
    "food_temperature": "Food temperature",
    "handwashing": "Handwashing",
    "sanitizer": "Sanitizer",
    "date_marking": "Date marking",
    "permit": "Permit",
    "training": "Training",
}
EMPLOYEE_TAG = "employee_items"

# Status levels: r = closure, o = unsatisfactory (open, failing), y = conditional, g = approved, n = any other status.
LEVEL_RED, LEVEL_UNSATISFACTORY, LEVEL_CONDITIONAL, LEVEL_APPROVED, LEVEL_OTHER, LEVEL_NONE = (
    "r",
    "o",
    "y",
    "g",
    "n",
    "",
)
LEVEL_BY_STATE = {
    State.CLOSED: LEVEL_RED,
    State.FAILING: LEVEL_UNSATISFACTORY,
    State.FIXES_OWED: LEVEL_CONDITIONAL,
    State.GOOD: LEVEL_APPROVED,
    State.NO_GRADE: LEVEL_OTHER,
}
# A week's cell shows its worst status. Any status outranks "no inspection".
LEVEL_RANK = {
    LEVEL_NONE: 0,
    LEVEL_OTHER: 1,
    LEVEL_APPROVED: 2,
    LEVEL_CONDITIONAL: 3,
    LEVEL_UNSATISFACTORY: 4,
    LEVEL_RED: 5,
}
# One character per strip cell (places.json; places.js decodes it with the same table).
# Lowercase: inspector notes on file. Uppercase: status only. Digit: roaches or rodents cited (notes always on file).
Coverage = frozenset[str]  # ISO dates that some weekly report on file covers
NO_INSPECTION_CODE = "."
PASSED_LAST_CODE = "+"  # follows a cell's code: the week's last result was a pass, though a worse one came first
NOTHING_ON_FILE_CODE = "_"  # no city report or news summary on file covers most days of the week
ON_FILE_MIN_DAYS = DAYS_PER_WEEK // 2 + 1  # a strip week is on file when more than half its days are
NOTES_CODES = {LEVEL_APPROVED: "g", LEVEL_CONDITIONAL: "y", LEVEL_UNSATISFACTORY: "o", LEVEL_RED: "r", LEVEL_OTHER: "n"}
STATUS_ONLY_CODES = {
    LEVEL_APPROVED: "G",
    LEVEL_CONDITIONAL: "Y",
    LEVEL_UNSATISFACTORY: "O",
    LEVEL_RED: "R",
    LEVEL_OTHER: "N",
}
PEST_CODES = {LEVEL_APPROVED: "1", LEVEL_CONDITIONAL: "2", LEVEL_RED: "3", LEVEL_UNSATISFACTORY: "4", LEVEL_OTHER: "0"}
CELL_CLASSES = {
    NO_INSPECTION_CODE: "",
    NOTHING_ON_FILE_CODE: "nf",
    "g": "g",
    "y": "y",
    "r": "r",
    "o": "o",
    "n": "n2",
    "G": "g so",
    "Y": "y so",
    "R": "r so",
    "O": "o so",
    "N": "n2 so",
    "1": "g p",
    "2": "y p",
    "3": "r p",
    "4": "o p",
    "0": "n2 p",
}


# ---------- Published text ----------


def redact(text: str) -> str:
    """Inspectors sometimes write their own email or phone into a report; the site doesn't republish them."""
    return PHONE.sub(REDACTED_PHONE, EMAIL.sub(REDACTED_EMAIL, text))


def published(v: Violation) -> Violation:
    """The violation as the site may publish it: observation, rule and every labelled field redacted."""
    return replace(
        v,
        observation=redact(v.observation),
        rule=redact(v.rule),
        details=tuple((label, redact(value)) for label, value in v.details),
    )


def truncate(text: str, limit: int = QUOTE_CHARS) -> str:
    """Text up to `limit` characters, cut on a word with an ellipsis when longer."""
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + ELLIPSIS


def quote_for(v: Violation) -> str:
    """The inspector's own words about the pests: their labelled pest fields, else the start of the observation."""
    fields = [f"{label}: {QUOTE_INSTRUCTION.sub('', value)}" for label, value in v.details if label in QUOTE_LABELS]
    if fields:
        return redact(f" {MIDDOT} ".join(fields))
    return truncate(redact(v.observation))


def violation_lead(v: Violation) -> str:
    """The observation's opening sentence when its labelled fields are listed separately, else all of it."""
    if not v.details:
        return v.observation
    return LEAD_END.split(v.observation, maxsplit=1)[0]


def violation_title(v: Violation) -> str:
    """The item cited, or the category when the item is missing or repeats it."""
    return v.item if v.item and v.item != v.category else v.category


def report_text(inspection: Inspection) -> str:
    """Everything the report says about an inspection's violations, one paragraph per violation."""
    parts = ("\n".join(p for p in (v.category, v.item, v.rule, v.observation) if p) for v in inspection.violations)
    return "\n\n".join(parts)


# ---------- Dates and numbers ----------


def nice_date(iso: str) -> str:
    """'2026-10-29' -> 'Oct 29, 2026'."""
    day = date.fromisoformat(iso)
    return f"{day:%b} {day.day}, {day.year}"


def short_date(iso: str) -> str:
    """'2026-10-29' -> 'Oct 29'."""
    day = date.fromisoformat(iso)
    return f"{day:%b} {day.day}"


def clock(time: str) -> str:
    """'16:30' -> '4:30 pm'."""
    parsed = datetime.strptime(time, FEED_TIME_FORMAT)  # noqa: DTZ007 - a wall-clock time with no date or zone
    return f"{parsed:%I:%M %p}".lstrip("0").lower()


def when_text(iso: str, time: str | None) -> str:
    """'Oct 29, 2026, 4:30 pm', or just the date when the time isn't known."""
    return f"{nice_date(iso)}, {clock(time)}" if time else nice_date(iso)


def plural(count: int, one: str, many: str) -> str:
    """'1 inspection', '3 inspections'."""
    return f"{count} {one if count == 1 else many}"


def thousands(count: int) -> str:
    """'1,426'."""
    return f"{count:,}"


# ---------- Places ----------


def level(status: str) -> str:
    """The status's placard level: r (closure), o (unsatisfactory), y (conditional), g (approved), n (other)."""
    return LEVEL_BY_STATE[meaning(ALBUQUERQUE, status).state]


def has_headline_pest(kinds: tuple[str, ...]) -> bool:
    """Roaches or rodents among the pest tags."""
    return any(kind in HEADLINE_PESTS for kind in kinds)


def cites_headline_pests(inspection: Inspection) -> bool:
    """Any violation in the inspection cites roaches or rodents (a follow-up's recap of earlier findings doesn't)."""
    return not is_follow_up(inspection) and any(has_headline_pest(v.tags) for v in inspection.violations)


def public_id(inspection: Inspection) -> str:
    """The city's inspection number, or '' when the parser had to make one up (or the Journal is the source)."""
    made_up = inspection.inspection_id.startswith(SYNTHETIC_ID_PREFIX) or inspection.news is not None
    return "" if made_up else inspection.inspection_id


@dataclass(frozen=True)
class PestCitation:
    """One violation citing pests, as the place page states it."""

    date: str
    kinds: tuple[str, ...]  # pest tags, in ALL_PESTS order
    state: str  # live / dead / droppings / not_stated
    cleared: str | None  # next approved inspection, if any
    quote: str
    index: int  # the inspection's position in the place's timeline (newest first)
    status: str  # the status that day, as issued by the city

    @property
    def headline(self) -> bool:
        """Roaches or rodents."""
        return has_headline_pest(self.kinds)


@dataclass(frozen=True)
class ClosureRun:
    """A closure-or-unsatisfactory episode, the status that started it, and the closures inside it."""

    episode: Episode
    start_status: str
    closed: tuple[ClosedSpell, ...] = ()  # oldest first


@dataclass(frozen=True)
class Place:
    """Every inspection of one establishment in the window, newest first, with inspector text redacted."""

    slug: str
    name: str
    legal_name: str | None
    address: str
    lat_lng: tuple[float, float] | None
    inspections: tuple[Inspection, ...]
    closures: tuple[ClosureRun, ...]  # oldest first
    pests: tuple[PestCitation, ...]  # newest first
    spells: tuple[ClosedSpell, ...] = ()  # every closure and what reopened it, oldest first
    standing: tuple[Inspection, ...] = ()  # results still in force, one per permit as far as known, oldest first
    # The newest inspection printed under each other name: places joined by permit (identity.group).
    also_printed: tuple[Inspection, ...] = ()
    # The newest Journal-sourced inspection under each other name: joined by address and name (identity M9), shown.
    journal_names: tuple[Inspection, ...] = ()
    # (slug, name) of each place the records can't tell apart from this one: kept apart, flagged (identity.group).
    maybe_same: tuple[tuple[str, str], ...] = ()

    @property
    def closure_in_force(self) -> bool:
        """Some permit's result in force is a closure."""
        return any(is_closed(i.status) for i in self.standing)

    @property
    def merged_by_permit(self) -> bool:
        """Records under different names joined because they share a permit at this address: due a review."""
        return bool(self.also_printed)

    @property
    def latest(self) -> Inspection:
        """The most recent inspection."""
        return self.inspections[0]

    @property
    def with_notes(self) -> int:
        """How many inspections have inspector notes on file."""
        return sum(i.has_details for i in self.inspections)

    @property
    def described(self) -> tuple[Inspection, ...]:
        """Inspections a newspaper summary describes (no inspector notes; its own words, quoted)."""
        return tuple(i for i in self.inspections if i.news is not None and i.violations)

    @property
    def headline_pests(self) -> bool:
        """Roaches or rodents cited in any notes on file."""
        return any(p.headline for p in self.pests)

    @property
    def employee_items(self) -> bool:
        """Employee items cited in any notes on file."""
        return any(EMPLOYEE_TAG in v.tags for i in self.inspections for v in i.violations)


def _redacted(inspection: Inspection) -> Inspection:
    return replace(inspection, violations=tuple(published(v) for v in inspection.violations))


def _citations(inspections: tuple[Inspection, ...]) -> tuple[PestCitation, ...]:
    found = [
        PestCitation(
            date=inspection.date,
            kinds=tuple(tag for tag in v.tags if tag in ALL_PESTS),
            state=v.pest_state or "not_stated",
            cleared=cleared_on(inspections, inspection.date),
            quote=quote_for(v),
            index=index,
            status=inspection.status,
        )
        for index, inspection in enumerate(inspections)
        if not is_follow_up(inspection)
        for v in inspection.violations
        if any(tag in ALL_PESTS for tag in v.tags)
    ]
    return tuple(sorted(found, key=lambda c: c.date, reverse=True))


def _within(spell: ClosedSpell, episode: Episode) -> bool:
    return episode.start <= spell.start and (episode.end is None or spell.start <= episode.end)


def _closures(inspections: tuple[Inspection, ...], spells: tuple[ClosedSpell, ...]) -> tuple[ClosureRun, ...]:
    def start_status(episode: Episode) -> str:
        return next(i.status for i in inspections if i.date == episode.start and is_red(i.status))

    def run(episode: Episode) -> ClosureRun:
        return ClosureRun(episode, start_status(episode), tuple(s for s in spells if _within(s, episode)))

    return tuple(run(e) for e in closure_episodes(inspections))


def _lat_lng(inspections: tuple[Inspection, ...]) -> tuple[float, float] | None:
    return next(((i.lat, i.lng) for i in inspections if i.lat is not None and i.lng is not None), None)


def build_place(slug: str, inspections: list[Inspection]) -> Place:
    """One place from its inspections (any order); newest first, same-day ones by the feed's time."""
    ordered = tuple(_redacted(i) for i in reversed(chronological(tuple(inspections))))
    spells = tuple(closed_spells(ordered))
    printed = title(ordered)
    return Place(
        slug=slug,
        name=printed.name,
        legal_name=next((i.legal_name for i in ordered if i.legal_name), None),
        address=printed.address.strip(),
        lat_lng=_lat_lng(ordered),
        inspections=ordered,
        closures=_closures(ordered, spells),
        pests=_citations(ordered),
        spells=spells,
        standing=tuple(standing(ordered)),
        also_printed=also_printed(ordered, printed.name),
        journal_names=journal_printed(ordered, printed.name),
    )


def group_places(inspections: tuple[Inspection, ...]) -> list[Place]:
    """Inspections grouped by place (identity.group); most recently inspected first, then by name."""
    groups = group(inspections)
    built = {g.slug: build_place(g.slug, list(g.inspections)) for g in groups}
    places = [
        replace(built[g.slug], maybe_same=tuple((other, built[other].name) for other in g.maybe_same)) for g in groups
    ]
    places.sort(key=lambda p: p.name.casefold())
    places.sort(key=lambda p: p.latest.date, reverse=True)
    return places


# ---------- Week strip (settings.strip_weeks wide) ----------


@dataclass(frozen=True)
class Cell:
    """One week of the strip: its worst status level, whether only the status is known, and roaches/rodents."""

    level: str = LEVEL_NONE
    status_only: bool = True
    pest: bool = False
    on_file: bool = True  # some day of the week is in a report (or news summary) on file
    last_date: str = ""  # the week's newest inspection date, and its level: did the week end with a pass?
    last_level: str = LEVEL_NONE

    @property
    def passed_last(self) -> bool:
        """The week ended with a pass after a worse result: the cell shows the worst, capped to say how it ended."""
        return self.last_level == LEVEL_APPROVED and self.level != LEVEL_APPROVED


def week_index(today: date, iso: str) -> int:
    """Whole weeks between the inspection and today (0 = this week)."""
    return (today - date.fromisoformat(iso)).days // DAYS_PER_WEEK


def _add(cell: Cell, inspection: Inspection) -> Cell:
    """Add an inspection to its week; callers pass a place's inspections newest first, so a day's first is its last."""
    worst = level(inspection.status)
    newer = inspection.date > cell.last_date
    return Cell(
        level=worst if LEVEL_RANK[worst] > LEVEL_RANK[cell.level] else cell.level,
        status_only=cell.status_only and not inspection.has_details,
        pest=cell.pest or cites_headline_pests(inspection),
        on_file=cell.on_file,
        last_date=inspection.date if newer else cell.last_date,
        last_level=worst if newer else cell.last_level,
    )


def _on_file(today: date, weeks_ago: int, covered: Coverage) -> bool:
    """Most days of the strip week `weeks_ago` weeks back are in a report on file.

    Strip weeks count back from today, so each straddles two report weeks; "most" maps one missing report week to one
    marked strip week, whatever day today is.
    """
    first = weeks_ago * DAYS_PER_WEEK
    on_file = sum((today - timedelta(days=first + n)).isoformat() in covered for n in range(DAYS_PER_WEEK))
    return on_file >= ON_FILE_MIN_DAYS


def strip_cells(
    inspections: tuple[Inspection, ...], today: date, weeks: int = WEEKS, covered: Coverage | None = None
) -> tuple[Cell, ...]:
    """The last `weeks` weeks, oldest on the left, newest (this week) on the right.

    With `covered`, a week most of whose days no report on file covers is marked (code "_"): nothing could show there.
    """
    on_file = [covered is None or _on_file(today, weeks - 1 - column, covered) for column in range(weeks)]
    cells = [Cell(on_file=known) for known in on_file]
    for inspection in inspections:
        weeks_ago = week_index(today, inspection.date)
        if not 0 <= weeks_ago < weeks:
            continue
        column = weeks - 1 - weeks_ago
        cells[column] = _add(cells[column], inspection)
    return tuple(cells)


def cell_code(cell: Cell) -> str:
    """One character for the cell (see CELL_CLASSES)."""
    if cell.level == LEVEL_NONE:
        return NO_INSPECTION_CODE if cell.on_file else NOTHING_ON_FILE_CODE
    if cell.pest:
        return PEST_CODES[cell.level]
    return (STATUS_ONLY_CODES if cell.status_only else NOTES_CODES)[cell.level]


def strip_code(cells: tuple[Cell, ...]) -> str:
    """The whole strip, one character per week, each followed by "+" when that week ended with a pass."""
    return "".join(cell_code(c) + (PASSED_LAST_CODE if c.passed_last else "") for c in cells)


def strip_label(inspections: tuple[Inspection, ...], weeks: int = WEEKS) -> str:
    """The strip's accessible name: the newest dated statuses, then how many more."""
    listed = "; ".join(f"{nice_date(i.date)}: {i.status}" for i in inspections[:ARIA_LIST_MAX])
    extra = len(inspections) - ARIA_LIST_MAX
    more = f"; and {extra} more" if extra > 0 else ""
    return f"Inspections in the last {plural(weeks, 'week', 'weeks')}: {listed}{more}"


def strip_start(today: date, weeks: int = WEEKS) -> date:
    """The oldest day the strip's leftmost cell covers."""
    return today - timedelta(days=weeks * DAYS_PER_WEEK - 1)


def strip_caption(weeks: int = WEEKS) -> str:
    """What a strip covers, said once above it: 'Past 52 weeks · one tick per week'."""
    return f"Past {plural(weeks, 'week', 'weeks')} {MIDDOT} one tick per week"


def recent_text(inspections: tuple[Inspection, ...]) -> str:
    """The newest dated statuses as one line, for phones where the strip is hidden; a day's repeats said once."""
    groups: list[tuple[str, str, int]] = []
    for inspection in inspections:
        key = (short_date(inspection.date), inspection.status)
        if groups and groups[-1][:2] == key:
            groups[-1] = (*key, groups[-1][2] + 1)
            continue
        groups.append((*key, 1))
    shown = [f"{day} {status}" + (f" ({count} results)" if count > 1 else "") for day, status, count in groups]
    return f" {MIDDOT} ".join(shown[:RECENT_MAX])


def tick_spacing(base: int, weeks: int) -> int:
    """A month-tick spacing set for a WEEKS-wide strip, scaled to `weeks` columns (rounded up, at least 1)."""
    return max(1, -(-base * weeks // WEEKS))


def month_ticks(today: date, weeks: int = WEEKS) -> list[tuple[str, bool]]:
    """(month name or '', hidden on phones) for each strip column: a name where a new month starts."""
    lead, every = tick_spacing(MONTH_TICK_LEAD, weeks), tick_spacing(MONTH_TICK_EVERY, weeks)
    ticks: list[tuple[str, bool]] = []
    last_month, shown = 0, 0
    for column in range(weeks):
        day = today - timedelta(days=(weeks - 1 - column) * DAYS_PER_WEEK)
        fresh, last_month = day.month != last_month, day.month
        if column < lead or not fresh:
            ticks.append(("", False))
            continue
        ticks.append((f"{day:%b}", shown % every != 0))
        shown += 1
    return ticks


# ---------- Place page lines ----------


def coverage_line(place: Place) -> str:
    """How many inspections have inspector notes (or a paper's description) on file; never a pest-free claim."""
    total = plural(len(place.inspections), "inspection", "inspections")
    if not place.with_notes and not place.described:
        return f"Inspector notes on file for none of its {total} in this period, so pest citations can't be shown."
    line = f"Inspector notes on file for {place.with_notes} of {total}."
    if place.described:
        outlet = next(i.news.outlet for i in place.described if i.news)
        line += f" The {outlet} described {plural(len(place.described), 'other', 'others')} in its own words."
    sources = "notes or descriptions" if place.described else "notes"
    return line if place.headline_pests else f"{line} None of those {sources} mention roaches or rodents."


def pest_reading(citation: PestCitation) -> str:
    """This site's reading of the inspector's words, e.g. 'Roaches, live'."""
    kinds = ", ".join(PEST_LABEL[k] for k in citation.kinds if k in HEADLINE_PESTS)
    return f"{kinds}, {STATE_LABEL[citation.state]}"


def other_pest_kinds(citation: PestCitation) -> str:
    """Every pest kind cited, e.g. 'Flies, Other pests'."""
    return ", ".join(PEST_LABEL[k] for k in citation.kinds)


def closure_start(run: ClosureRun) -> str:
    """'Oct 3, 2026: Closure Re-Inspection Required (2 failing inspections in a row)'."""
    count = run.episode.failed_inspections
    repeat = f" ({count} failing inspections in a row)" if count > 1 else ""
    return f"{nice_date(run.episode.start)}: {run.start_status}{repeat}"


def closure_end(run: ClosureRun) -> str | None:
    """'Next inspection: Approved, Oct 9, 2026.'; None while no later approved inspection is on record."""
    if run.episode.end is None:
        return None
    return f"Next inspection: {run.episode.end_status}, {nice_date(run.episode.end)}."


# ---------- What the city's reports say ----------


def stated(inspections: tuple[Inspection, ...], reports: tuple[Report, ...]) -> tuple[Inspection, ...]:
    """What the site may state: inspections a weekly report on file prints, dated inside the week it covers.

    The status feed has no declaration a reader can open, and an inspection dated outside its report's week is a
    typo in the report (Simply Sweet by Darci, "1/29/2026" in the Jan 27-31, 2025 report): both stay off the site.
    """
    weeks = {r.file: (r.week_start, r.week_end) for r in reports}
    return tuple(i for i in inspections if i.has_details and _in_week(i, weeks.get(i.report_file)))


def _in_week(inspection: Inspection, week: tuple[str | None, str | None] | None) -> bool:
    if week is None:
        return False
    first, last = week
    return (first or inspection.date) <= inspection.date <= (last or inspection.date)


def readable(reports: tuple[Report, ...]) -> tuple[Report, ...]:
    """The reports that could be read: a skipped report's week has no report on file; it is not a quiet week."""
    return tuple(r for r in reports if r.layout != LAYOUT_UNREADABLE)


def covered_days(reports: tuple[Report, ...]) -> Coverage:
    """Every date inside a weekly report's week, for the reports on file."""
    days: set[str] = set()
    for report in reports:
        if not (report.week_start and report.week_end):
            continue
        days.update(_dates(report.week_start, report.week_end))
    return frozenset(days)


def _dates(first: str, last: str) -> list[str]:
    start, end = date.fromisoformat(first), date.fromisoformat(last)
    return [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]


def unbroken(first: str, last: str, covered: Coverage) -> bool:
    """Every day from first to last is in a weekly report on file, so no inspection between them can be missing."""
    return all(day in covered for day in _dates(first, last))


MAYBE_SAME = "May be the same business as"


def maybe_same_text(place: Place) -> str:
    """'May be the same business as Taco Bell': the places the records can't tell apart from this one, else ""."""
    if not place.maybe_same:
        return ""
    return f"{MAYBE_SAME} {' and '.join(name for _, name in place.maybe_same)}"


def permit_lines(place: Place) -> list[Inspection]:
    """The place's permit lines in the latest weekly report that lists it, one per distinct line, as printed."""
    report = place.latest.report_file
    found: dict[tuple[str | None, str | None, str], Inspection] = {}
    for i in place.inspections:
        if i.report_file == report and i.operational_status:
            found.setdefault((i.permit_type, i.permit_number, i.operational_status), i)
    return list(found.values())


def permit_line_text(line: Inspection) -> str:
    """'Food Establishment (Permit # PT0156723): Operational Status - Open', the city's own line reordered (en dash)."""
    return f"{line.permit_type or 'Permit'} (Permit # {line.permit_number}): Operational Status \u2013 {line.operational_status}"


def latest_result_text(place: Place) -> str:
    """'Latest result in the weekly reports on file: Approved, Oct 28, 2026 (Corrective Action Compliance)'."""
    latest = place.latest
    if latest.news is not None:
        return f"Latest result on file: {latest.status}, {nice_date(latest.date)} ({news_label(latest.news)})"
    return (
        f"Latest result in the weekly reports on file: {latest.status}, "
        f"{when_text(latest.date, latest.time)} ({latest.kind})"
    )


def _span(start: str | None, end: str | None) -> str:
    """' (11:30 am → 4:00 pm)' when both times are known."""
    if start is None or end is None:
        return ""
    return f" ({clock(start)} {RIGHT_ARROW} {clock(end)})"


def closed_text(spell: ClosedSpell, covered: Coverage) -> str:
    """How long a closure lasted, stated only when every day between the two inspections is in a report on file."""
    closed = when_text(spell.start, spell.start_time)
    if spell.end is None:
        return f"Closed {closed}. No reopening inspection in the weekly reports on file."
    if not unbroken(spell.start, spell.end, covered):
        return (
            f"Closed {closed}. The next inspection in the weekly reports on file, "
            f"{when_text(spell.end, spell.end_time)}, found {spell.end_status}; reports for some days in between "
            "aren't on file, so it may have reopened sooner."
        )
    if spell.days == 0:
        return f"Closed and reopened the same day{_span(spell.start_time, spell.end_time)}: {spell.end_status}."
    days = plural(spell.days or 0, "day", "days")
    return f"Closed {days}: {short_date(spell.start)} to {nice_date(spell.end)}, reopened as {spell.end_status}."


def reopened_flag(place: Place, covered: Coverage) -> str:
    """'Closed 6 days, reopened Oct 9': the latest closure, when the reports on file cover every day of it."""
    if not place.closures or not is_open(place.latest.status) or is_red(place.latest.status):
        return ""
    if place.closure_in_force:
        return ""
    ended = [s for s in place.closures[-1].closed if s.end is not None]
    if not ended or not unbroken(ended[-1].start, ended[-1].end or ended[-1].start, covered):
        return ""
    spell = ended[-1]
    if spell.days == 0:
        return f"Closed and reopened {short_date(spell.start)}"
    return f"Closed {plural(spell.days or 0, 'day', 'days')}, reopened {short_date(spell.end or spell.start)}"


def notice_count_text(inspection: Inspection) -> str:
    """A This-week card's line when it isn't quoting pests."""
    if inspection.has_details:
        return plural(len(inspection.violations), "violation listed", "violations listed")
    count = "Unknown number of" if inspection.violation_count is None else str(inspection.violation_count)
    return f"{count} violations (inspector notes not on file)"


def amended_text(inspection: Inspection) -> str | None:
    """A note when a later report changed the status."""
    if inspection.amended_from is None:
        return None
    return f"First reported as \u201c{inspection.amended_from}\u201d; a later report changed it."


def news_label(source: NewsSource) -> str:
    """'Albuquerque Journal, Nov 19, 2026': a newspaper summary, by outlet and publication date."""
    return f"{source.outlet}, {nice_date(source.published)}"


def source_label(inspection: Inspection, week_start: str | None) -> str:
    """'Week of Oct 25 report (PDF, p. 3)'."""
    week = f"Week of {short_date(week_start)}" if week_start else "Weekly"
    page = f", p. {inspection.page}" if inspection.page else ""
    return f"{week} report (PDF{page})"


def kind_line(inspection: Inspection) -> str:
    """'Routine Food Establishment Inspection - #12345 - '; '' when neither is known (a Journal summary)."""
    if inspection.news is not None:
        return ""
    parts = [inspection.kind]
    if public_id(inspection):
        parts.append(f"#{public_id(inspection)}")
    return f" {MIDDOT} ".join(parts) + f" {MIDDOT} "


# ---------- Reports and this week ----------


def reports_in_window(reports: tuple[Report, ...], since: date) -> tuple[Report, ...]:
    """Weekly reports that end inside the window."""
    return tuple(r for r in reports if r.week_end and r.week_end >= since.isoformat())


def covering_report(reports: tuple[Report, ...], day: str) -> Report | None:
    """A report whose week includes the day."""
    return next((r for r in reports if r.week_start and r.week_end and r.week_start <= day <= r.week_end), None)


def latest_report(reports: tuple[Report, ...]) -> Report | None:
    """The report with the newest week."""
    dated = [r for r in reports if r.week_end and r.week_start]
    return max(dated, key=lambda r: r.week_end or "", default=None)


Visit = tuple[Place, Inspection]


def visits_between(places: list[Place], first: str, last: str) -> list[Visit]:
    """Every inspection dated first..last, newest first."""
    found = [(p, i) for p in places for i in p.inspections if first <= i.date <= last]
    return sorted(found, key=lambda v: v[1].date, reverse=True)


@dataclass(frozen=True)
class Period:
    """The newest stretch of inspections (a week, a month, everything) and where its pest citations come from."""

    start: str
    end: str
    visits: tuple[Visit, ...]
    covered: bool  # an archived weekly report covers the newest date
    pest_report: Report | None  # the report pest citations come from when not taken from the period's own visits
    pest_visits: tuple[Visit, ...]
    own_pests: bool = False  # pest citations come from the period's own visits

    @property
    def red(self) -> list[Visit]:
        """Closure results at places still closed: one reopened since is listed by its reopening, not here."""
        return [v for v in self.visits if level(v[1].status) == LEVEL_RED and reopening_of(*v) is None]

    @property
    def unsatisfactory(self) -> list[Visit]:
        """Unsatisfactory results: the place stays open."""
        return [v for v in self.visits if level(v[1].status) == LEVEL_UNSATISFACTORY]

    @property
    def other(self) -> list[Visit]:
        """Every other result."""
        return [v for v in self.visits if level(v[1].status) not in (LEVEL_RED, LEVEL_UNSATISFACTORY)]


def select_period(places: list[Place], reports: tuple[Report, ...], span_days: int | None) -> Period | None:
    """The newest date and the span_days before it (None: every inspection on file), and its pest citations.

    A week is the covering report's own week when a report on file covers the newest date, so the page and the report
    name the same days; otherwise the newest date and the six days before it.

    Pest citations come from the period's own visits when a report covers the newest date, or when the period is
    longer than a week (its older days are in reports on file). A week whose newest date no report covers takes
    them from the latest report on file instead.
    """
    newest = max((p.latest.date for p in places), default=None)
    if newest is None:
        return None
    start, end = _report_week(reports, newest, span_days) or (_first_day(places, newest, span_days), newest)
    visits = visits_between(places, start, end)
    covered = covering_report(reports, newest) is not None
    own = covered or span_days is None or span_days > WEEK_SPAN_DAYS
    report = None if own else latest_report(reports)
    pest_pool = visits if own else _report_visits(places, report)
    pests = tuple(v for v in pest_pool if cites_headline_pests(v[1]))
    return Period(start, end, tuple(visits), covered, report, pests, own)


def _report_week(reports: tuple[Report, ...], newest: str, span_days: int | None) -> tuple[str, str] | None:
    """A week page's span is the report's own week when a report on file covers the newest date."""
    report = covering_report(reports, newest) if span_days == WEEK_SPAN_DAYS else None
    if report is None or not (report.week_start and report.week_end):
        return None
    return report.week_start, report.week_end


def _first_day(places: list[Place], newest: str, span_days: int | None) -> str:
    if span_days is None:
        return min(i.date for p in places for i in p.inspections)
    return (date.fromisoformat(newest) - timedelta(days=span_days)).isoformat()


def select_week(places: list[Place], reports: tuple[Report, ...]) -> Period | None:
    """The newest 7 days; pest citations from that week if a report covers its newest date, else the latest report."""
    return select_period(places, reports, WEEK_SPAN_DAYS)


def _report_visits(places: list[Place], report: Report | None) -> list[Visit]:
    if report is None or report.week_start is None or report.week_end is None:
        return []
    return visits_between(places, report.week_start, report.week_end)


# ---------- Reopened after a closure ----------


@dataclass(frozen=True)
class Reopening:
    """A place closed by one inspection and reopened by a later one (signals.closed_spells), with both inspections."""

    place: Place
    spell: ClosedSpell
    closure: Inspection
    reopening: Inspection

    @property
    def still_failing(self) -> bool:
        """Reopened by an Unsatisfactory result: open under a red sticker, not passed."""
        return is_red(self.reopening.status)


def _spell_inspection(place: Place, day: str | None, time: str | None, wanted: str | None) -> Inspection | None:
    """The oldest of the place's inspections on that day, at that time, with that status."""
    return next((i for i in reversed(place.inspections) if (i.date, i.time, i.status) == (day, time, wanted)), None)


def _closure_of(place: Place, spell: ClosedSpell) -> Inspection | None:
    return next(
        (
            i
            for i in reversed(place.inspections)
            if (i.date, i.time) == (spell.start, spell.start_time) and is_closed(i.status)
        ),
        None,
    )


def _still_closed(place: Place, spell: ClosedSpell) -> bool:
    """Some permit's result in force is a closure from this spell: that permit never reopened (only another did)."""
    return any(is_closed(i.status) and spell.start <= i.date <= (spell.end or i.date) for i in place.standing)


def _reopening(place: Place, spell: ClosedSpell) -> Reopening | None:
    closure = _closure_of(place, spell)
    reopening = _spell_inspection(place, spell.end, spell.end_time, spell.end_status)
    if closure is None or reopening is None or _still_closed(place, spell):
        return None
    return Reopening(place, spell, closure, reopening)


def _ends(spell: ClosedSpell, inspection: Inspection) -> bool:
    return (spell.end, spell.end_time, spell.end_status) == (inspection.date, inspection.time, inspection.status)


def reopening_of(place: Place, closure: Inspection) -> Reopening | None:
    """What reopened the place after this closure inspection, if anything has; None while still closed."""
    ordered = chronological(place.inspections)
    later = ordered[ordered.index(closure) + 1 :]
    reopening = next((i for i in later if is_open(i.status)), None)
    if reopening is None:
        return None
    spell = next((s for s in place.spells if _ends(s, reopening)), None)
    return None if spell is None else _reopening(place, spell)


def _reopened_between(spell: ClosedSpell, first: str, last: str) -> bool:
    """Reopened on a day first..last, a later day than the closure: closed and reopened the same day never counts."""
    return spell.end is not None and first <= spell.end <= last and spell.start < spell.end


def reopenings(places: list[Place], first: str, last: str) -> list[Reopening]:
    """Places reopened by an inspection dated first..last after a closure on an earlier day, newest reopening first."""
    found = [
        reopened
        for place in places
        for spell in place.spells
        if _reopened_between(spell, first, last)
        for reopened in [_reopening(place, spell)]
        if reopened is not None
    ]
    by_name = sorted(found, key=lambda r: r.place.name.casefold())
    return sorted(by_name, key=lambda r: r.spell.end or "", reverse=True)


def notice_quote(place: Place, inspection: Inspection) -> str | None:
    """The inspector's words about roaches or rodents that day, for a This-week card."""
    return next((c.quote for c in place.pests if c.date == inspection.date and c.headline), None)


def unique_places(visits: list[Visit]) -> list[Place]:
    """Each visit's place once, in visit order."""
    seen: dict[str, Place] = {}
    for place, _ in visits:
        seen.setdefault(place.slug, place)
    return list(seen.values())


# ---------- Most failing results over the strip's weeks ----------


@dataclass(frozen=True)
class FailureRecord:
    """One place's failing results in the strip's weeks, counted in days (several permits the same day count once)."""

    place: Place
    closed_days: int
    unsatisfactory_days: int
    pest_days: int  # days roaches or rodents were cited
    last_failed: str  # the latest closure or unsatisfactory date


def _days_where(inspections: list[Inspection], wanted: Callable[[Inspection], bool]) -> int:
    return len({i.date for i in inspections if wanted(i)})


def failure_record(place: Place, since: str) -> FailureRecord | None:
    """The place's closures, unsatisfactory results and pest citations from `since` on; None with no failing result."""
    shown = [i for i in place.inspections if i.date >= since]
    failing = [i.date for i in shown if level(i.status) in (LEVEL_RED, LEVEL_UNSATISFACTORY)]
    if not failing:
        return None
    return FailureRecord(
        place=place,
        closed_days=_days_where(shown, lambda i: level(i.status) == LEVEL_RED),
        unsatisfactory_days=_days_where(shown, lambda i: level(i.status) == LEVEL_UNSATISFACTORY),
        pest_days=_days_where(shown, cites_headline_pests),
        last_failed=max(failing),
    )


def failure_records(places: list[Place], since: str) -> list[FailureRecord]:
    """Places with a failing result since `since`, most closure days first.

    Then most unsatisfactory days, then most pest days; ties by the latest failure, newest first, then by name.
    """
    found = [record for place in places if (record := failure_record(place, since)) is not None]
    found.sort(key=lambda r: r.place.name.casefold())
    found.sort(key=lambda r: r.last_failed, reverse=True)
    found.sort(key=lambda r: (r.closed_days, r.unsatisfactory_days, r.pest_days), reverse=True)
    return found


def failure_text(record: FailureRecord) -> str:
    """'Closed on 2 days · Unsatisfactory on 1 day · Roaches or rodents cited on 1 day', zero counts left out."""
    parts = [
        (record.closed_days, "Closed on"),
        (record.unsatisfactory_days, "Unsatisfactory on"),
        (record.pest_days, "Roaches or rodents cited on"),
    ]
    return f" {MIDDOT} ".join(f"{label} {plural(count, 'day', 'days')}" for count, label in parts if count)
