# Copyright (c) 2026 nm_health contributors
"""Fetch and load every agency not asked lately, many servers side by side and one agency at a time on each.

Why: docs/DESIGN.md#the-update-run
"""

import json
import subprocess
import sys
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from nm_health.agencies import collect
from nm_health.agencies.record import Agency

TRIES = 2  # a fetch that stopped goes on from what it saved, once the server's other agencies are done
SAID_LENGTH = 300
Run = Callable[[str, str], tuple[bool, str]]


@dataclass(frozen=True)
class Wait:
    """How many hours to leave an agency alone after a fetch: longer for those that take most of a day to ask."""

    hours: int
    slow: Mapping[str, int] = field(default_factory=dict)  # hours by agency id, where it isn't `hours`

    def is_over(self, agency_id: str, fetched: str, now: datetime) -> bool:
        """Whether the agency may be asked again."""
        return datetime.fromisoformat(fetched) <= now - timedelta(hours=self.slow.get(agency_id, self.hours))


@dataclass
class Outcome:
    """What became of each agency, by id."""

    loaded: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)  # with what the last try said


def due(agencies: Iterable[Agency], raw_dir: Path, now: datetime, wait: Wait) -> list[Agency]:
    """The agencies not fetched for their hours, the longest ago first; one never fetched comes before all."""
    asked = [(collect.fetched_at(raw_dir / agency.id), agency) for agency in agencies]
    late = [(when, agency) for when, agency in asked if not when or wait.is_over(agency.id, when, now)]
    return [agency for _, agency in sorted(late, key=lambda found: found[0])]


def lines(agencies: Iterable[Agency], raw_dir: Path) -> list[list[str]]:
    """The agencies' ids in groups that share no server, so each group can run beside the others."""
    groups: list[tuple[set[str], list[str]]] = []
    for agency in agencies:
        servers = _servers(agency, raw_dir)
        sharing = [group for group in groups if group[0] & servers]
        apart = [group for group in groups if not group[0] & servers]
        joined = [agency_id for _, ids in sharing for agency_id in ids]
        groups = [*apart, (servers.union(*(theirs for theirs, _ in sharing)), [*joined, agency.id])]
    return [ids for _, ids in groups]


def _servers(agency: Agency, raw_dir: Path) -> set[str]:
    """Who runs the sites the last download came from. "a.example.com" and "b.example.com" are often one server."""
    manifest = raw_dir / agency.id / collect.MANIFEST
    urls = [agency.page_url]
    if manifest.exists():
        urls = [file["url"] for file in json.loads(manifest.read_text(encoding="utf-8"))["files"]]
    hosts = {urlsplit(url).hostname or "" for url in urls}
    return {".".join(host.split(".")[-2:]) for host in hosts}


def run(groups: list[list[str]], most_servers: int, command: Run, say: Callable[[str], None]) -> Outcome:
    """Fetch and load each group's agencies in turn. One that fails doesn't stop the others."""
    outcome, loading = Outcome(), Lock()

    def one(agency_id: str) -> bool:
        good, said = command("fetch", agency_id)
        if good:
            with loading:  # the database takes one writer at a time
                good, loaded = command("load", agency_id)
            said = f"{said}\n{loaded}" if good else loaded
        say(f"{datetime.now().astimezone():%H:%M} {said if good else f'{agency_id} stopped: {said}'}")
        if good:
            outcome.loaded.append(agency_id)
            outcome.failed.pop(agency_id, None)
        else:
            outcome.failed[agency_id] = said
        return good

    def in_turn(group: list[str]) -> None:
        left = group
        for _ in range(TRIES):
            left = [agency_id for agency_id in left if not one(agency_id)]

    with ThreadPoolExecutor(most_servers) as pool:
        list(pool.map(in_turn, groups))
    return outcome


def command(name: str, agency_id: str) -> tuple[bool, str]:
    """Run one of our own commands for one agency by itself, so whatever breaks there breaks alone."""
    asked = [sys.executable, "-m", "nm_health", "agencies", name, agency_id]
    done = subprocess.run(asked, capture_output=True, text=True, check=False)
    if done.returncode:
        return False, (done.stderr.strip().splitlines() or ["no word why"])[-1][:SAID_LENGTH]
    return True, done.stdout.strip()
