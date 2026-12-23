# Copyright (c) 2026 nm_health contributors
"""The project's own reader before and after this work, on the surprises of cases.py: right, set aside, or wrong.

    PYTHONPATH=. uv run python scripts/pdf_bakeoff/readers.py CASES_DIR

"Before" is the code of the commit named below, taken from git. No detail pages here, so the cross-check
against them can't help: this is the table reader alone.
"""

import subprocess
import sys
import types
from collections.abc import Callable
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from score import Row, squeeze, surprise_truth

from nm_health.ingest import summary
from nm_health.ingest.pdf_pages import page_texts, table_rows

BEFORE = "1c3e3a6"  # main on 2026-12-23
KEYS = ("name", "address", "permit", "date", "id", "type", "status")


def _before(name: str) -> types.ModuleType:
    command = ["git", "show", f"{BEFORE}:nm_health/ingest/{name}.py"]
    module = types.ModuleType(f"{name}_before")
    sys.modules[module.__name__] = module  # dataclasses look their module up
    exec(subprocess.run(command, check=True, capture_output=True, text=True).stdout, module.__dict__)  # noqa: S102 - this repository's own code
    return module


def _row(record: dict[str, Any]) -> Row:
    permit = (record["permit"] or {}).get("permit_number", "")
    return {
        **record["establishment"],
        "permit": permit,
        "id": record["id_num"],
        **{k: record[k] for k in ("date", "type", "status")},
    }


def _tally(records: list[dict[str, Any]], aside: int, truth: list[Row]) -> str:
    want = {squeeze("".join(row[key] for key in KEYS)) for row in truth}
    got = [squeeze("".join(_row(record)[key] for key in KEYS)) for record in records]
    wrong = sum(row not in want for row in got)
    return (
        f"{len(got) - wrong} right"
        + (f", {aside} set aside" if aside else "")
        + (f", **{wrong} WRONG**" if wrong else "")
    )


def _outcome(read: Callable[[list[list[str]]], tuple[list[Any], int]], rows: list[list[str]], truth: list[Row]) -> str:
    try:
        records, aside = read(rows)
    except ValueError as refused:  # each version's own SummaryLayoutError
        return f"week refused ({str(refused).split(': ')[1][:40]}...)"
    return _tally(records, aside, truth) if records or aside else "week refused (no rows)"


def main() -> None:
    """One line per surprise."""
    before, pages_before = _before("summary"), _before("pdf_pages")

    def now(rows: list[list[str]]) -> tuple[list[Any], int]:
        reading = summary.read_summary(rows)
        return list(reading.records), sum(len(doubt.rows) for doubt in reading.set_aside)

    print("| surprise | before | now |\n|---|---|---|")  # noqa: T201 - the output
    for path in sorted((Path(sys.argv[1]) / "surprises").glob("V*.pdf"), key=lambda p: int(p.name[1:].split("_")[0])):
        numbers, truth = range(1, len(page_texts(path)) + 1), surprise_truth(path.with_suffix(".json"))
        old = _outcome(lambda found: (before.read_summary(found), 0), pages_before.table_rows(path, numbers), truth)
        print(f"| {path.stem} | {old} | {_outcome(now, table_rows(path, numbers), truth)} |")  # noqa: T201 - the output


if __name__ == "__main__":
    main()
