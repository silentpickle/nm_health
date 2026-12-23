# Copyright (c) 2026 nm_health contributors
"""Where does the name end? Ways to split "NAME - ADDRESS", on every real place whose split is known.

    uv run python scripts/pdf_bakeoff/splits.py [PYTHON_WITH_USADDRESS] [PYTHON_WITH_LIBPOSTAL]

The city's status feed gives each place's name and address in separate fields: about 4,000 true answers. Each is
printed in several styles of dash, and each way of splitting is right, wrong, or refuses.
"""

import gzip
import json
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

from nm_health.feed import COMPANY, latest_raw, records_of
from nm_health.identity import strip_city
from nm_health.ingest.summary import read_summary
from nm_health.settings import load

STYLES = ("{} - {}", "{}- {}", "{} -{}", "{}-{}", "{} – {}", "{}–{}", "{}, {}", "{} {}")  # noqa: RUF001 - printed so
OLD_PATTERN = re.compile(r"^(?P<name>\S.*?)\s+-\s+(?P<address>\d.*)$")
DASH = re.compile(r"\s*[-–—]\s*(?=\d)")  # noqa: RUF001 - as printed
HEADER = ["Inspection Date", "Inspection ID Number", "Inspection Type", "Inspection Status", "Page #"]
VISIT = ["12/14/2026", "RT-1", "Routine", "Approved", "4"]
EDGES = " -–—,"  # noqa: RUF001 - as printed
# Each parser's own program: reads headings as a JSON list, writes where each address starts (-1: found none).
USADDRESS = """
import json, sys, usaddress
def start(text):
    at = 0
    for word, label in usaddress.parse(text):
        at = text.index(word.strip("(),"), at) if word.strip("(),") else at
        if label == "AddressNumber": return at
    return -1
print(json.dumps([start(t) for t in json.load(sys.stdin)]))
"""
LIBPOSTAL = """
import json, sys
from postal.parser import parse_address
def start(text):
    found = [value for value, label in parse_address(text) if label == "house_number"]
    return text.lower().rfind(found[0]) if found else -1
print(json.dumps([start(t) for t in json.load(sys.stdin)]))
"""

Split = tuple[str, str] | None


def places() -> list[tuple[str, str]]:
    """Every (name, address) the feed has given, once."""
    settings, found = load(), set()
    for folder in settings.feed_raw_dir.glob("*"):
        latest = latest_raw(settings, int(folder.name))
        for row in records_of(gzip.decompress(latest.read_bytes())) if latest else []:
            name, address = str(row.get(COMPANY) or ""), strip_city(str(row.get("street_address") or ""))
            found.add((" ".join(name.split()), " ".join(address.split())))
    return sorted((name, address) for name, address in found if name and address)


def old_pattern(text: str) -> Split:
    """The reader's pattern until December 2026."""
    found = OLD_PATTERN.match(text)
    return (found["name"], found["address"]) if found else None


def first_dash(text: str) -> Split:
    """The first dash with a digit after it: the obvious loosening."""
    found = DASH.search(text)
    return (text[: found.start()], text[found.end() :]) if found else None


def reader(text: str) -> Split:
    """The project's reader now."""
    records = read_summary([[text], HEADER, VISIT]).records
    return (records[0]["establishment"]["name"], records[0]["establishment"]["address"]) if records else None


def parsed_by(python: str, program: str) -> Callable[[list[str]], Iterator[Split]]:
    """An address parser in its own environment; the name is what comes before the street number it finds."""

    def split(texts: list[str]) -> Iterator[Split]:
        out = subprocess.run(
            [python, "-c", program], input=json.dumps(texts), capture_output=True, text=True, check=True
        )
        for text, start in zip(texts, json.loads(out.stdout), strict=True):
            yield (text[:start].rstrip(EDGES), text[start:]) if start > 0 else None

    return split


def _each(split: Callable[[str], Split]) -> Callable[[list[str]], Iterator[Split]]:
    return lambda texts: map(split, texts)


def main() -> None:
    """Print right / wrong / refused for each way and style."""
    truth = places()
    ways = {"old pattern": _each(old_pattern), "first dash": _each(first_dash), "the reader now": _each(reader)}
    parsers = dict(zip(("usaddress", "libpostal"), sys.argv[1:], strict=False))
    ways |= {
        name: parsed_by(python, {"usaddress": USADDRESS, "libpostal": LIBPOSTAL}[name])
        for name, python in parsers.items()
    }
    print(f"{len(truth)} places\n\n| way | " + " | ".join(f"`{s.format('NAME', '1 ST')}`" for s in STYLES) + " |")  # noqa: T201 - the output
    print("|---" * (len(STYLES) + 1) + "|")  # noqa: T201 - the output
    for way, split in ways.items():
        cells = []
        for style in STYLES:
            got = list(split([style.format(*pair) for pair in truth]))
            right = sum(found == pair for found, pair in zip(got, truth, strict=True))
            cells.append(f"{right} / {len(truth) - right - got.count(None)} / {got.count(None)}")
        print(f"| {way} | " + " | ".join(cells) + " |")  # noqa: T201 - the output


if __name__ == "__main__":
    if not Path("config.toml").exists():
        sys.exit("run from the project's root")
    main()
