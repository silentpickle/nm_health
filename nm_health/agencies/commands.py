# Copyright (c) 2026 nm_health contributors
"""``nm-health agencies fetch|load|update|sort|quiet|told|serve|backup|restore``: collect agencies, load, keep a copy."""

import argparse
import re
import sqlite3
import sys
import time
from collections.abc import Iterable
from contextlib import closing
from datetime import UTC, date, datetime

from nm_health import settings as settings_module
from nm_health.agencies import backup, collect, history, queries, store, told_in_notes, update, web
from nm_health.agencies.record import Agency, Visit
from nm_health.agencies.registry import AGENCIES
from nm_health.commands import window_start
from nm_health.settings import Settings

# Seen in Fresno, Detroit, Flathead and Lewis and Clark counties. Real places have "test" in their names too: kitchens,
# "Test of Time Bakery".
MADE_UP = re.compile(
    r"\btest (facility|parcel|pool|food & pool|m \d)|\bback office test\b|^zz test\b|^\d a test$", re.IGNORECASE
)

MOST_SHOWN = 100  # characters of a rule, in a list of rules


def _say(line: str) -> None:
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def chosen(names: list[str]) -> list[Agency]:
    """The agencies named, or all of them."""
    unknown = [name for name in names if name not in AGENCIES]
    if unknown:
        msg = f"no agency {', '.join(unknown)}; known: {', '.join(AGENCIES)}"
        raise store.LoadError(msg)
    return [AGENCIES[name] for name in names or AGENCIES]


def fetch(agency: Agency, settings: Settings, since: date) -> list[str]:
    """Save the agency's data under its folder; returns what to say about it."""
    began = time.monotonic()
    folder = settings.agencies_raw_dir / agency.id
    with collect.alone(folder):
        saver = collect.start(folder, settings.agencies_user_agent, settings.timeout_seconds, settings.agencies_pause)
        agency.fetch(saver, since)
        kept = history.carry_over(agency, saver, folder, since)
        collect.finish(saver, folder)
    said = [f"{agency.id}: saved {len(saver.files):,} files in {time.monotonic() - began:.0f}s"]
    if kept:
        said.append(f"  kept {kept:,} inspections the site no longer shows")
    return [*said, *(f"  the source's server fails on {url}" for url in saver.failed)]


def real_places(visits: Iterable[Visit]) -> tuple[list[Visit], list[str]]:
    """Visits to real places, and the names of those an agency made up to try its system."""
    every = list(visits)
    made_up = {visit.name for visit in every if MADE_UP.search(visit.name)}
    return [visit for visit in every if visit.name not in made_up], sorted(made_up)


def in_window(visits: Iterable[Visit], since: str, until: str) -> tuple[list[Visit], int]:
    """Visits from the first day kept to the day of the fetch, and how many are dated after it (a typing slip)."""
    recent = [visit for visit in visits if visit.date >= since]
    kept = [visit for visit in recent if visit.date <= until]
    return kept, len(recent) - len(kept)


def _expect_no_big_loss(conn: sqlite3.Connection, agency_id: str, found: int, least_share: float) -> None:
    """A source that breaks can answer with little; keep what we have until a person has looked."""
    row = conn.execute("SELECT inspections FROM agencies WHERE id = ?", (agency_id,)).fetchone()
    had = row["inspections"] if row else 0
    if found < had * least_share:
        msg = f"{agency_id}: only {found:,} inspections, and {had:,} are loaded. If that is right, load it --anyway"
        raise store.LoadError(msg)


def load(agency: Agency, settings: Settings, since: date, *, anyway: bool = False) -> list[str]:
    """Read the agency's saved data into the database; returns what to say about it."""
    folder = settings.agencies_raw_dir / agency.id
    fetched = collect.fetched_at(folder)
    if not fetched:
        msg = f"{agency.id}: nothing saved yet; run: nm-health agencies fetch {agency.id}"
        raise store.LoadError(msg)
    real, made_up = real_places(history.read(agency, folder))
    visits, future = in_window(real, since.isoformat(), fetched[: len("2026-12-17")])
    with closing(store.connect(settings.agencies_db)) as conn:
        _expect_no_big_loss(conn, agency.id, len(visits), 0 if anyway else settings.agencies_least_share)
        loaded = store.load(conn, agency, visits, fetched)
    said = [f"{agency.id}: {loaded.inspections:,} inspections of {loaded.places:,} places, to {loaded.last_day}"]
    if future:
        said.append(f"  left out {future:,} dated after the download")
    if made_up:
        said.append(f"  left out {len(made_up):,} made-up test places: {', '.join(made_up)}")
    unlisted = loaded.unlisted.items()
    return said + [f"  left out {n:,}: result {word!r} is not in its status table" for word, n in unlisted]


def cmd_fetch(args: argparse.Namespace) -> None:
    """Download each agency's data."""
    settings = settings_module.load()
    for agency in chosen(args.agency):
        for line in fetch(agency, settings, window_start(settings)):
            _say(line)


def cmd_load(args: argparse.Namespace) -> None:
    """Load each agency's saved data into the database."""
    settings = settings_module.load()
    for agency in chosen(args.agency):
        for line in load(agency, settings, window_start(settings), anyway=args.anyway):
            _say(line)


def cmd_update(args: argparse.Namespace) -> None:
    """Fetch and load the agencies not asked lately, then name those that failed and those gone quiet."""
    settings = settings_module.load()
    raw_dir = settings.agencies_raw_dir
    wait = update.Wait(settings.agencies_update_hours, dict(settings.agencies_slow_hours))
    late = update.due(chosen(args.agency), raw_dir, datetime.now(tz=UTC), wait)
    groups = update.lines(late, raw_dir)
    _say(f"{len(late)} agencies to update, on {len(groups)} servers")
    outcome = update.run(groups, settings.agencies_update_servers, update.command, _say)
    _say(f"{len(outcome.loaded)} updated, {len(outcome.failed)} failed")
    for agency_id, said in sorted(outcome.failed.items()):
        _say(f"  {agency_id}: {said}")
    cmd_quiet(args)
    if outcome.failed:
        raise SystemExit(1)


def cmd_backup(args: argparse.Namespace) -> None:
    """Copy each agency's last finished download to the bucket."""
    settings = settings_module.load()
    bucket = backup.connect(settings.agencies_bucket)
    folders = [settings.agencies_raw_dir / agency.id for agency in chosen(args.agency)]
    for folder in folders:
        if args.agency or collect.fetched_at(folder):
            _say(backup.backup(bucket, folder))


def cmd_restore(args: argparse.Namespace) -> None:
    """Bring each agency's newest backup back."""
    settings = settings_module.load()
    bucket = backup.connect(settings.agencies_bucket)
    for agency in chosen(args.agency):
        _say(backup.restore(bucket, settings.agencies_raw_dir / agency.id))


def quiet(rows: Iterable[sqlite3.Row], most_days: int) -> list[str]:
    """What to say of each agency whose newest inspection was already old when we last asked."""
    behind = [(_days_behind(row), row) for row in rows]
    late = sorted(((days, row) for days, row in behind if days > most_days), key=lambda found: -found[0])
    return [
        f"{row['id']}: newest inspection {row['last_day']}, {days} days before we asked on {_day_asked(row)}"
        for days, row in late
    ]


def _day_asked(row: sqlite3.Row) -> date:
    return datetime.fromisoformat(row["fetched_at"]).date()


def _days_behind(row: sqlite3.Row) -> int:
    return (_day_asked(row) - date.fromisoformat(row["last_day"])).days


def cmd_quiet(_args: argparse.Namespace) -> None:
    """Name the agencies whose data has stopped moving."""
    settings = settings_module.load()
    with closing(queries.open_read_only(settings.agencies_db)) as conn:
        said = quiet(queries.agencies(conn), settings.agencies_quiet_days)
    for line in said or ["no agency has gone quiet"]:
        _say(line)


def cmd_sort(_args: argparse.Namespace) -> None:
    """Sort every loaded citation by subject again, after the rules change, and list the commonest left unsorted."""
    settings = settings_module.load()
    with closing(store.connect(settings.agencies_db)) as conn:
        store.sort_again(conn)
        left = queries.unsorted_citations(conn)
    _say("sorted; the commonest with no subject:" if left else "sorted; every citation has a subject")
    for row in left:
        _say(f"{row['count']:>6,}  {row['agency']}  {row['code']}  {row['text'][:MOST_SHOWN]}")


def cmd_told(_args: argparse.Namespace) -> None:
    """List closings told only in notes, one line each, tab-separated for a spreadsheet."""
    settings = settings_module.load()
    with closing(queries.open_read_only(settings.agencies_db)) as conn:
        for told in told_in_notes.told(conn):
            newest = "latest" if told.newest else "earlier"
            _say(f"{told.agency}\t{told.day}\t{told.name}\t{told.result}\t{newest}\t{told.words}\t{told.link}")


def cmd_serve(_args: argparse.Namespace) -> None:
    """Serve the pages on this computer."""
    settings = settings_module.load()
    _say(f"http://localhost:{settings.agencies_port}")
    web.serve(settings)


def add_commands(subparsers: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """Register the ``agencies`` commands on the main CLI."""
    parser = subparsers.add_parser("agencies", help="Other agencies' inspections, in one local database")
    commands = parser.add_subparsers(dest="agencies_command", required=True)
    for name, run, words in (
        ("fetch", cmd_fetch, "Download"),
        ("load", cmd_load, "Load into the database"),
        ("update", cmd_update, "Download and load what wasn't asked lately"),
        ("backup", cmd_backup, "Copy the download to R2"),
        ("restore", cmd_restore, "Bring the download back from R2"),
    ):
        command = commands.add_parser(name, help=f"{words}: all agencies, or those named")
        command.add_argument("agency", nargs="*", help="agency ids; none means all")
        command.set_defaults(func=run)
        if run is cmd_load:
            command.add_argument("--anyway", action="store_true", help="even if most inspections are gone")
    p_sort = commands.add_parser(
        "sort", help="Sort loaded citations by subject again, after changing the subject rules"
    )
    p_sort.set_defaults(func=cmd_sort)
    p_quiet = commands.add_parser("quiet", help="Name the agencies whose data has stopped moving")
    p_quiet.set_defaults(func=cmd_quiet)
    p_told = commands.add_parser("told", help="List closings told only in inspectors' notes, for a person to check")
    p_told.set_defaults(func=cmd_told)
    p_serve = commands.add_parser("serve", help="Serve the pages on this computer")
    p_serve.set_defaults(func=cmd_serve)
