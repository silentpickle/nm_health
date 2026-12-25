# Copyright (c) 2026 nm_health contributors
"""One inspection record shape for every report format the city has used."""

from dataclasses import dataclass, field

from nm_health.statuses import ALBUQUERQUE, Meaning, meaning


@dataclass(frozen=True)
class Violation:
    """One cited item."""

    category: str
    item: str
    rule: str
    observation: str
    tags: tuple[str, ...] = ()
    # Pest evidence state when a pest tag applies: "live", "dead", "droppings" or "not_stated".
    pest_state: str | None = None
    # Labelled fields the inspector filled in, in order, e.g. (("Pest Type", "Cockroaches"), ("Location", "...")).
    details: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class NewsSource:
    """A newspaper's summary of a city weekly report that wasn't saved: where a reader can check it."""

    outlet: str  # "Albuquerque Journal"
    url: str  # the article
    published: str  # ISO yyyy-mm-dd
    saved: str  # our saved record of it, relative to the site root: "news/abqjournal-3165262.html"
    archived: str = ""  # an Internet Archive copy, when one exists


@dataclass(frozen=True)
class Inspection:
    """One inspection as one weekly report states it."""

    inspection_id: str
    date: str  # ISO yyyy-mm-dd
    kind: str
    status: str
    name: str
    address: str
    permit_number: str | None
    permit_type: str | None
    report_file: str
    page: int | None
    violations: tuple[Violation, ...] = field(default_factory=tuple)
    # Legal name when `name` is a DBA ("Long Cao LLC" for "Dragon Sushi").
    legal_name: str | None = None
    # False for inspections known only from the city's status feed: status and counts, no violation text.
    has_details: bool = True
    # Count reported by the status feed; for detailed inspections len(violations) is authoritative.
    violation_count: int | None = None
    lat: float | None = None
    lng: float | None = None
    # The status an earlier report gave before a later (amended) report changed it.
    amended_from: str | None = None
    # Local start time "HH:MM" from the status feed; None when the feed doesn't list this inspection.
    time: str | None = None
    # The weekly report's own "Operational Status" (Open / Closed) on the permit line above this inspection's row;
    # None when the report prints no permit line for it.
    operational_status: str | None = None
    # Set when no city report on file prints this inspection and a newspaper's summary of that report does
    # (nm_health.news_fold): report_file is then "" and has_details False.
    news: NewsSource | None = None
    # What another agency's own table says its status word means; None for Albuquerque's (`means`).
    stated: Meaning | None = None
    # Its place among one day's inspections, oldest first, where the agency's records say; 0 when they don't.
    rank: int = 0

    @property
    def means(self) -> Meaning:
        """What the status says about the place and its doors, in the inspecting agency's own terms."""
        return self.stated or meaning(ALBUQUERQUE, self.status)


@dataclass(frozen=True)
class SetAside:
    """Part of a weekly report the reader couldn't be sure of: kept off the lists and shown as the city printed it.

    Why: docs/DESIGN.md#one-odd-row-never-hides-the-week
    """

    printed: str  # the place as printed above the rows
    rows: tuple[str, ...]  # each inspection row's cells, as printed
    why: str

    @property
    def closures(self) -> int:
        """Rows that print a closure: never to be left out without a word."""
        return sum("closure" in row.casefold() for row in self.rows)
