# Copyright (c) 2026 nm_health contributors
"""City of Albuquerque: the same inspections the static site shows, from the weekly reports and news summaries."""

import json
from collections.abc import Iterator
from dataclasses import asdict
from datetime import date
from pathlib import Path

from nm_health import settings as settings_module
from nm_health.agencies.collect import Row, Saver, saved_json
from nm_health.agencies.record import Agency, Finding, Visit
from nm_health.feed import today_utc
from nm_health.news import load_links
from nm_health.rebuild import rebuild
from nm_health.site_html import site_data
from nm_health.statuses import ALBUQUERQUE

FILE = "inspections.json"


def fetch(saver: Saver, since: date) -> None:
    """Read every archived PDF once (about two minutes) and keep the result; `archive` collects the PDFs."""
    settings = settings_module.load()
    links = tuple(load_links(settings.news_links))
    places = site_data(rebuild(settings, since), settings, today_utc().date(), links).places
    rows = [
        {**asdict(inspection), "slug": place.slug, "name": place.name, "address": place.address}
        for place in places
        for inspection in place.inspections
    ]
    saver.keep(json.dumps({"pdf_base_url": settings.pdf_base_url, "rows": rows}).encode(), FILE, settings.report_url)


def read(folder: Path) -> Iterator[Visit]:
    """One visit per inspection."""
    saved = saved_json(folder, FILE)
    for row in saved["rows"]:
        yield _visit(row, saved["pdf_base_url"])


def _visit(row: Row, pdf_base_url: str) -> Visit:
    link = f"{pdf_base_url}{row['report_file']}#page={row['page']}" if row["report_file"] else ""
    return Visit(
        id=f"{row['inspection_id']}-{row['date']}",
        place_id=row["slug"],
        name=row["name"],
        address=row["address"],
        city="Albuquerque",
        lat=row["lat"],
        lng=row["lng"],
        date=row["date"],
        order=row["time"] or "",
        kind=row["kind"],
        result=row["status"],
        link=row["news"]["url"] if row["news"] else link,
        findings=tuple(Finding(v["item"], v["category"], v["observation"]) for v in row["violations"]),
    )


AGENCY = Agency(
    id="albuquerque",
    name="City of Albuquerque Environmental Health Department",
    area="Albuquerque, New Mexico",
    state="NM",
    page_url="https://www.cabq.gov/environmentalhealth/food-safety",
    statuses=ALBUQUERQUE,
    fetch=fetch,
    read=read,
    ids_are_slugs=True,
    caution="Unsatisfactory means open, with a re-check due. Weeks with no city report come from news summaries.",
)
