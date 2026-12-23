# Copyright (c) 2026 nm_health contributors
"""Two techniques that need no pattern: places we already know, and two readers that must agree.

PYTHONPATH=. uv run python scripts/pdf_bakeoff/agreement.py RESULTS_DIR
"""

import json
import sys
from itertools import pairwise, product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from score import FIELDS, GOLDEN, Row, read_table, squeeze, surprise_truth, weekly_truth

FIRST = "tags-pdfplumber"
SECONDS = ("poppler-layout", "pymupdf", "tables-pdfplumber", "ocr-tesseract", "ocr-apple", "ocr-rapidocr")


def known_places() -> None:
    """Of each report's places, how many some earlier report had printed the same way (letters and digits)."""
    seen: set[str] = set()
    old = total = 0
    stems = [path.stem for path in sorted((GOLDEN / "summary_records").glob("20*.json"))]
    for before, stem in pairwise(["", *stems]):
        places = {squeeze(row["place"]) for row in weekly_truth(stem)}
        if before and seen:
            old, total = old + len(places & seen), total + len(places)
        seen |= places
    print(f"known from an earlier report: {old} of {total} places")  # noqa: T201 - the output


def _by_key(rows: list[Row]) -> dict[tuple[str, str, int], Row]:
    out: dict[tuple[str, str, int], Row] = {}
    for row in rows:
        key = squeeze(row.get("id", "")), squeeze(row.get("date", ""))
        out[(*key, sum(found[:2] == key for found in out))] = row
    return out


def _differ(a: Row | None, b: Row | None) -> bool:
    if a is None or b is None:
        return a is not b
    return any(squeeze(a.get(f, "")).removeprefix("pg") != squeeze(b.get(f, "")).removeprefix("pg") for f in FIELDS)


def _tally(first: Path, second: Path, truth: list[Row]) -> tuple[int, int, int, int]:
    """Inspections; first reader wrong and flagged; wrong and not flagged; right but flagged."""
    a, b = (_by_key(read_table(json.loads(path.read_text(encoding="utf-8"))["pages"])) for path in (first, second))
    want = _by_key(truth)
    keys = want.keys() | a.keys() | b.keys()
    flagged = {key for key in keys if _differ(a.get(key), b.get(key))}
    wrong = {key for key in keys if _differ(a.get(key), want.get(key))}
    return len(want), len(wrong & flagged), len(wrong - flagged), len(flagged - wrong)


def _set_tally(results: Path, name: str, second: str) -> list[int]:
    found = [0, 0, 0, 0]
    for path in sorted((results / name / second).glob("*.json")):
        cases = results.parent / "cases" / name / path.name
        truth = weekly_truth(path.stem) if name == "weekly" else surprise_truth(cases)
        one = _tally(results / name / FIRST / path.name, path, truth)
        found = [a + b for a, b in zip(found, one, strict=True)]
    return found


def two_readers(results: Path) -> None:
    """The tags read first; each second reader checks it."""
    print("\n| second reader | set | inspections | caught | missed | false alarms |\n|---|---|---|---|---|---|")  # noqa: T201 - the output
    for second, name in product(SECONDS, ("weekly", "surprises")):
        print(f"| {second} | {name} | " + " | ".join(map(str, _set_tally(results, name, second))) + " |")  # noqa: T201 - the output


if __name__ == "__main__":
    known_places()
    two_readers(Path(sys.argv[1]))
