# Copyright (c) 2026 nm_health contributors
"""Fetch an agency's data and save it before anything reads it.

Why: docs/DESIGN.md#many-agencies-one-database
"""

import csv
import fcntl
import gzip
import hashlib
import io
import json
import re
import shutil
import ssl
import time
import urllib.parse
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

import certifi
from python_calamine import CalamineWorkbook

from nm_health.archive import download

RETRY_WAITS = (5, 60, 300)  # seconds before each new try; the last outlasts a short loss of connection
SERVER_ERROR = 500  # HTTP statuses from here up are the server's trouble and worth another try
MOST_FAILED = 5  # addresses a source may fail on before the fetch stops
MANIFEST = "manifest.json"  # written last: a folder without one is an unfinished fetch
PARTIAL_SUFFIX = ".partial"
LOCK_SUFFIX = ".lock"
UNFINISHED_SUFFIX = ".unfinished"  # what a stopped fetch had saved, for the next one to reuse
SOCRATA_PAGE = 25_000
ARCGIS_PAGE = 2_000
MS_PER_SECOND = 1000
NAME_CHARS = 8
WRITING_SUFFIX = ".writing"
DISTINCT = "distinct "
NOT_SLUG = re.compile(r"[^a-z0-9]+")
# macOS's own list lacks the root most Socrata sites use (GlobalSign R46).
TRUST = ssl.create_default_context(cafile=certifi.where())
Row = dict[str, Any]


class SourceError(Exception):
    """An agency's answer is not the data asked for."""


@dataclass
class Saver:
    """Downloads into one folder, noting where each file came from."""

    folder: Path
    user_agent: str
    timeout_seconds: int
    pause_seconds: float
    files: list[dict[str, str]] = field(default_factory=list)
    earlier: tuple[Path, ...] = ()  # folders of earlier fetches
    failed: list[str] = field(default_factory=list)  # addresses the source fails on every time

    def once(self, url: str, name: str) -> bytes:
        """`get`, unless an earlier fetch saved `name`. Only for an answer that never changes under its name."""
        body = self.reuse(url, name)
        return self.get(url, name) if body is None else body

    def reuse(self, source: str, name: str) -> bytes | None:
        """What an earlier fetch saved as `name`, saved here too."""
        for folder in self.earlier:
            saved = folder / f"{name}.gz"
            if saved.exists():
                body = gzip.decompress(saved.read_bytes())
                self.keep(body, name, source)
                return body
        return None

    def get(self, url: str, name: str, question: Row | None = None) -> bytes:
        """Fetch url (posting the question, if any), save it gzipped as `name`.gz, and return it."""
        body = self._download(url, None if question is None else json.dumps(question).encode())
        self.keep(body, name, url)
        time.sleep(self.pause_seconds)
        return body

    def attempt(self, url: str, name: str) -> bytes | None:
        """`get`, or None when the source's server fails on this one address; the fetch reports those."""
        try:
            return self.get(url, name)
        except HTTPError as error:
            if error.code < SERVER_ERROR or len(self.failed) == MOST_FAILED:
                raise
        self.failed.append(url)
        return None

    def skip(self, url: str) -> None:
        """Go on without an address whose answer the source can't give; `finish` lists those, and too many stop us."""
        if len(self.failed) == MOST_FAILED:
            msg = f"{url}: more than {MOST_FAILED} reports the site won't give"
            raise SourceError(msg)
        self.failed.append(url)

    def keep(self, body: bytes, name: str, source: str) -> None:
        """Save body gzipped as `name`.gz and note where it came from."""
        writing = self.folder / f"{name}{WRITING_SUFFIX}"  # so a stopped fetch never leaves half a file to reuse
        writing.write_bytes(gzip.compress(body, mtime=0))
        writing.replace(self.folder / f"{name}.gz")
        self.files.append({"file": f"{name}.gz", "url": source, "sha256": hashlib.sha256(body).hexdigest()})

    def _download(self, url: str, question: bytes | None) -> bytes:
        return patiently(lambda: download(url, self.user_agent, self.timeout_seconds, TRUST, question))


def patiently[T](ask: Callable[[], T]) -> T:
    """What ask() gives, trying again when the trouble may pass; a refusal is raised at once."""
    for wait in RETRY_WAITS:
        try:
            return ask()
        except (URLError, HTTPException, TimeoutError, ConnectionError, ssl.SSLError) as error:
            _raise_refusal(error)
            time.sleep(wait)
    return ask()


def _raise_refusal(error: Exception) -> None:
    if isinstance(error, HTTPError) and error.code < SERVER_ERROR:
        raise error


@contextmanager
def alone(folder: Path) -> Iterator[None]:
    """Hold the folder's download for this process; a second one would move the first one's files away."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    with folder.with_name(folder.name + LOCK_SUFFIX).open("w") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            msg = f"{folder.name}: another download of it is running"
            raise SourceError(msg) from error
        yield


def start(folder: Path, user_agent: str, timeout_seconds: int, pause_seconds: float) -> Saver:
    """A saver writing beside `folder`; `finish` puts it in place, so a failed fetch leaves the last good one."""
    partial = folder.with_name(folder.name + PARTIAL_SUFFIX)
    unfinished = folder.with_name(folder.name + UNFINISHED_SUFFIX)
    partial.mkdir(parents=True, exist_ok=True)
    unfinished.mkdir(exist_ok=True)
    for saved in partial.iterdir():
        saved.replace(unfinished / saved.name)
    return Saver(partial, user_agent, timeout_seconds, pause_seconds, earlier=(unfinished, folder))


def finish(saver: Saver, folder: Path) -> None:
    """Write the manifest and replace the agency's last fetch with this one."""
    body = {
        "fetched_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "failed": saver.failed,
        "files": saver.files,
    }
    (saver.folder / MANIFEST).write_text(json.dumps(body, indent=1), encoding="utf-8")
    shutil.rmtree(folder, ignore_errors=True)
    saver.folder.rename(folder)
    shutil.rmtree(folder.with_name(folder.name + UNFINISHED_SUFFIX), ignore_errors=True)


def fetched_at(folder: Path) -> str:
    """When the saved data was fetched; "" when nothing complete is saved."""
    manifest = folder / MANIFEST
    if not manifest.exists():
        return ""
    return str(json.loads(manifest.read_text(encoding="utf-8"))["fetched_at"])


# ---------- Socrata and ArcGIS, which most open data runs on ----------


def _rows(body: bytes, url: str) -> list[Row]:
    found = json.loads(body)
    if isinstance(found, dict) and "features" in found:
        found = [{**f["attributes"], "geometry": f.get("geometry")} for f in found["features"]]
    if not isinstance(found, list):
        msg = f"not rows: {url}: {str(found)[:200]}"
        raise SourceError(msg)
    return found


def save_socrata(saver: Saver, resource: str, name: str, *, columns: str, where: str = "") -> None:
    """Save a Socrata dataset's rows, page by page; name the columns so private ones are never fetched.

    Columns may start with "distinct ", for a dataset that repeats its rows; pages then go by the first column.
    """
    order = columns.removeprefix(DISTINCT).partition(",")[0] if columns.startswith(DISTINCT) else ":id"
    offset, got = 0, SOCRATA_PAGE
    while got == SOCRATA_PAGE:
        query = {"$select": columns, "$order": order, "$limit": str(SOCRATA_PAGE), "$offset": str(offset)}
        url = f"{resource}?{urllib.parse.urlencode({**query, **({'$where': where} if where else {})})}"
        got = len(_rows(saver.get(url, f"{name}-{offset:07d}.json"), url))
        offset += got


def _row_number(layer: str, saver: Saver) -> str:
    """The layer's own name for its row number column (OBJECTID, ObjectId, ...)."""
    url = f"{layer}?f=json"
    about = json.loads(saver.get(url, f"about-{hashlib.sha256(url.encode()).hexdigest()[:NAME_CHARS]}.json"))
    return next(str(f["name"]) for f in about["fields"] if f["type"] == "esriFieldTypeOID")


def save_arcgis(saver: Saver, layer: str, name: str, *, columns: str, where: str = "1=1") -> None:
    """Save an ArcGIS layer's rows and points, page by page, in the order of its row number."""
    key = _row_number(layer, saver)
    last, got = -1, 1
    while got:
        query = {
            "where": f"({where}) AND {key} > {last}",
            "outFields": f"{key},{columns}",
            "orderByFields": key,
            "resultRecordCount": str(ARCGIS_PAGE),
            "outSR": "4326",
            "f": "json",
        }
        url = f"{layer}/query?{urllib.parse.urlencode(query)}"
        rows = _rows(saver.get(url, f"{name}-{last + 1:09d}.json"), url)
        got = len(rows)
        last = int(rows[-1][key]) if rows else last


def saved_rows(folder: Path, name: str) -> Iterator[Row]:
    """Every row saved under `name` by save_socrata or save_arcgis."""
    for path in sorted(folder.glob(f"{name}-*.json.gz")):
        yield from _rows(gzip.decompress(path.read_bytes()), path.name)


def saved_json(folder: Path, name: str) -> Any:  # noqa: ANN401 - whatever the agency published
    """A saved JSON file."""
    return json.loads(gzip.decompress((folder / f"{name}.gz").read_bytes()))


def saved_csv(folder: Path, name: str) -> Iterator[Row]:
    """Every row of a saved CSV file, by its header; a row with too few or too many cells stops the load."""
    body = gzip.decompress((folder / f"{name}.gz").read_bytes()).decode("utf-8-sig", "replace")
    rows = csv.reader(io.StringIO(body, newline=""))
    header = [column.strip() for column in next(rows)]
    for row in filter(None, rows):
        if len(row) != len(header):
            msg = f"{name} line {rows.line_num}: {len(row)} cells, not {len(header)}"
            raise SourceError(msg)
        yield dict(zip(header, row, strict=True))


def saved_sheet(folder: Path, name: str) -> Iterator[Row]:
    """Every row of a saved workbook's first sheet, by its header."""
    body = io.BytesIO(gzip.decompress((folder / f"{name}.gz").read_bytes()))
    rows = CalamineWorkbook.from_filelike(body).get_sheet_by_index(0, load_merged_cells=False).iter_rows()
    header = [str(column).strip() for column in next(rows)]
    for row in rows:
        yield dict(zip(header, map(_whole, row), strict=True))


def _whole(value: object) -> object:
    """A workbook keeps every number as a decimal: 3785930.0 is 3785930."""
    return int(value) if isinstance(value, float) and value.is_integer() else value


def saved_names(folder: Path, name: str) -> list[str]:
    """The files inside a saved zip."""
    with zipfile.ZipFile(io.BytesIO(gzip.decompress((folder / f"{name}.gz").read_bytes()))) as archive:
        return sorted(archive.namelist())


def saved_zip_member(folder: Path, name: str, member: str) -> str:
    """The text of one file inside a saved zip."""
    with zipfile.ZipFile(io.BytesIO(gzip.decompress((folder / f"{name}.gz").read_bytes()))) as archive:
        return archive.read(member).decode("utf-8-sig", "replace")


# ---------- Reading cells ----------


def text(row: Row, column: str) -> str:
    """The cell as one trimmed line of text; "" when empty."""
    value = row.get(column)
    return "" if value is None else " ".join(str(value).split())


def slugged(*words: str) -> str:
    """'ihop-3141-10-206-05892' from any words: lower case, a hyphen for everything else."""
    return NOT_SLUG.sub("-", " ".join(words).lower()).strip("-")


def day(row: Row, column: str) -> str:
    """'2026-12-17T00:00:00.000' -> '2026-12-17'."""
    return text(row, column)[: len("2026-12-17")]


def us_day(row: Row, column: str) -> str:
    """'12/17/2026' -> '2026-12-17'; "" when empty."""
    value = text(row, column)
    if not value:
        return ""
    month, dom, year = value.split("/")
    return date(int(year), int(month), int(dom)).isoformat()


def epoch_day(row: Row, column: str) -> str:
    """An ArcGIS date (milliseconds) whose UTC calendar day is the inspection's; "" when empty."""
    return local_day(row, column, "UTC")


def local_day(row: Row, column: str, zone: str) -> str:
    """An ArcGIS date that is a true moment, as the calendar day in the agency's time zone; "" when empty."""
    value = row.get(column)
    if value is None:
        return ""
    return datetime.fromtimestamp(int(value) / MS_PER_SECOND, tz=ZoneInfo(zone)).date().isoformat()


def number(row: Row, column: str) -> float | None:
    """The cell as a number; None when empty or zero (an unset coordinate)."""
    value = row.get(column)
    return float(value) if value not in (None, "") and float(value) else None


def groups(rows: Iterator[Row], *keys: str) -> dict[tuple[str, ...], list[Row]]:
    """Rows of one inspection together: many datasets print one row per violation."""
    found: dict[tuple[str, ...], list[Row]] = {}
    for row in rows:
        found.setdefault(tuple(text(row, k) for k in keys), []).append(row)
    return found
