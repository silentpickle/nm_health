# Copyright (c) 2026 nm_health contributors
"""San Francisco: one row per inspection, with everything it cited run together in one column."""

import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path

from nm_health.agencies.collect import Row, Saver, day, number, save_socrata, saved_rows, text
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.statuses import CLOSED, FIXES_OWED, GOOD, status_table

RESOURCE = "https://data.sf.gov/resource/tvy3-wexg.json"
FILE = "inspections"
COLUMNS = (
    "permit_number,dba,street_address,inspection_date,inspection_type,facility_rating_status,violation_codes,"
    "latitude,longitude"
)
# Before each violation the city prints the state's section numbers and a dash: "114259, 114259.1 - Eliminate the ...".
# Some have the dash alone.
CITED = re.compile(r"(?:^|, )(?:Section )?((?:1\d{4,6}[\d.,()\[\] a-zA-Z-]*?)?) ?- (?=[A-Z])")
STATUSES = status_table({"Pass": GOOD, "Conditional Pass": FIXES_OWED, "Closure": CLOSED})


def fetch(saver: Saver, since: date) -> None:
    """Save inspections since the date."""
    save_socrata(saver, RESOURCE, FILE, columns=COLUMNS, where=f"inspection_date >= '{since}'")


def read(folder: Path) -> Iterator[Visit]:
    """One visit per row; the city gives no inspection number, so its place in the file tells a day's apart."""
    for position, row in enumerate(saved_rows(folder, FILE)):
        yield _visit(position, row)


def findings(cited: str) -> tuple[Finding, ...]:
    """Each violation apart, its section numbers as the code; the whole text as one when it isn't printed that way."""
    starts = list(CITED.finditer(cited))
    if not starts or starts[0].start() != 0:
        return (Finding(cited),) if cited else ()
    ends = [match.start() for match in starts[1:]] + [len(cited)]
    return tuple(Finding(cited[match.end() : end], match[1]) for match, end in zip(starts, ends, strict=True))


def _visit(position: int, row: Row) -> Visit:
    permit, on = text(row, "permit_number"), day(row, "inspection_date")
    return Visit(
        id=f"{permit}/{on}/{position}",
        place_id=permit,
        name=text(row, "dba"),
        address=text(row, "street_address"),
        city="San Francisco",
        lat=number(row, "latitude"),
        lng=number(row, "longitude"),
        date=on,
        kind=text(row, "inspection_type"),
        result=text(row, "facility_rating_status"),
        link=f"{RESOURCE}?permit_number={permit}",
        findings=findings(text(row, "violation_codes")),
    )


AGENCY = Agency(
    id="san-francisco",
    name="San Francisco Department of Public Health",
    area="San Francisco, California",
    state="CA",
    page_url="https://data.sf.gov/d/tvy3-wexg",
    statuses=STATUSES,
    fetch=fetch,
    read=read,
)
