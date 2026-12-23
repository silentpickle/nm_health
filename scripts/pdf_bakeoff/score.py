# Copyright (c) 2026 nm_health contributors
"""Score what adapters.py saved: one neutral reader for every tool, so only the tool differs.

    PYTHONPATH=. uv run python scripts/pdf_bakeoff/score.py RESULTS_DIR CASES_DIR

RESULTS_DIR holds one folder per test set (weekly, surprises, damaged, others, details, legacy), each as adapters.py
wrote it. Prints Markdown tables. Letters and digits must match; spacing, case and punctuation needn't.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from nm_health.ingest.parser import InspectionReportParser
from nm_health.legacy_parser import parse_legacy

ROOT = Path(__file__).resolve().parent.parent.parent
GOLDEN = ROOT / "tests" / "golden"
TITLES = {
    "date": "inspection date",
    "id": "inspection id number",
    "type": "inspection type",
    "status": "inspection status",
    "page": "page #",
}
FIELDS = ("place", "permit", "type", "status", "page")
ENOUGH_TITLES = 4
DATE = re.compile(r"\d{2}/\d{2}/\d{4}")
PERMIT = re.compile(r"\(Permit\s*#\s*-\s*([A-Za-z0-9-]+)\)", re.IGNORECASE)
# A tool that gives a row as one string has lost its columns; these words are the only way left to part them.
ONE_STRING = re.compile(
    r"^(\S+)\s+(\S+)\s+(.*?)\s*((?:Conditional )?Approved|Unsatisfactory Re-Inspection required|"
    r"Closure Re-Inspection Required)\s*(?:Pg\.\s*)?(\d*)$",
    re.IGNORECASE,
)
DETAIL_REPORT = "2026-10-25_2026-10-31_0e0b9708501f"

Line = list[tuple[str, float, float]]
Row = dict[str, str]


def squeeze(text: str) -> str:
    """Letters and digits only."""
    return re.sub(r"[^a-z0-9]", "", text.casefold())


@dataclass
class Table:
    """The neutral reader's state: the last text line is the place, once a column header or permit follows it."""

    centers: dict[str, float] = field(default_factory=dict)
    text: str = ""
    place: str = ""
    permit: str = ""
    rows: list[Row] = field(default_factory=list)


FIELD_OF = {squeeze(title): name for name, title in TITLES.items()}


def _centers(line: Line) -> dict[str, float]:
    """Where each column's middle is, columns with titles we don't know included, so their values land in them."""
    return {FIELD_OF.get(squeeze(text), text): (x0 + x1) / 2 for text, x0, x1 in line}


def _visit(line: Line, centers: dict[str, float]) -> Row:
    if len(line) == 1:
        found = ONE_STRING.match(line[0][0])
        return dict(zip(TITLES, found.groups(), strict=True)) if found else {}
    row: Row = defaultdict(str)
    for text, x0, x1 in line:
        nearest = min(centers, key=lambda f: abs(centers[f] - (x0 + x1) / 2), default="date")
        row[nearest] = f"{row[nearest]} {text}".strip()
    return dict(row)


def _feed(table: Table, line: Line) -> None:
    texts = [text for text, _x0, _x1 in line]
    whole = texts[0] if len(set(texts)) == 1 else " ".join(texts)  # some tools repeat a merged cell's text
    centers = _centers(line)
    if len(centers.keys() & TITLES.keys()) >= ENOUGH_TITLES or all(
        squeeze(title) in squeeze(whole) for title in TITLES.values()
    ):
        table.centers, table.place, table.text = centers, table.text or table.place, ""
        return
    if permit := PERMIT.search(whole):
        table.permit, table.place, table.text = permit[1], table.text or table.place, ""
        return
    if DATE.match(whole):
        table.rows.append({**_visit(line, table.centers), "place": table.place, "permit": table.permit})
        return
    table.text = whole


def read_table(pages: list[list[Line]]) -> list[Row]:
    """The inspection rows in a tool's lines."""
    table = Table()
    for line in (line for page in pages for line in page if line):
        _feed(table, line)
    return table.rows


@dataclass
class Score:
    """Fields right, wrong and missing; rows under the wrong place; rows that don't exist; closures lost or misfiled."""

    right: int = 0
    wrong: int = 0
    missing: int = 0
    misfiled: int = 0
    invented: int = 0
    closures_bad: int = 0

    def add(self, other: "Score") -> None:
        """Add another report's score."""
        for name in vars(self):
            setattr(self, name, getattr(self, name) + getattr(other, name))


def _compare(want: Row, got: Row | None) -> Score:
    score = Score()
    for name in FIELDS:
        expected, found = squeeze(want[name]), squeeze((got or {}).get(name, "")).removeprefix("pg")
        if got is not None and expected == found:
            score.right += 1
        elif not found:
            score.missing += 1
        else:
            score.wrong += 1
            score.misfiled += name == "place"
    closed = "closure" in want["status"].casefold()
    score.closures_bad += closed and bool(
        score.misfiled or got is None or squeeze(got.get("status", "")) != squeeze(want["status"])
    )
    return score


def score_rows(expected: list[Row], rows: list[Row]) -> Score:
    """Every expected inspection against the tool's row with its ID and date."""
    found: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for row in rows:
        found[squeeze(row.get("id", "")), squeeze(row.get("date", ""))].append(row)
    total = Score()
    for want in expected:
        matches = found[squeeze(want["id"]), squeeze(want["date"])]
        total.add(_compare(want, matches.pop(0) if matches else None))
    total.invented = sum(map(len, found.values()))
    return total


def weekly_truth(stem: str) -> list[Row]:
    """The pinned summary records of an archived report."""
    records = json.loads((GOLDEN / "summary_records" / f"{stem}.json").read_text(encoding="utf-8"))
    return [
        {
            "place": f"{r['establishment']['name']} {r['establishment']['address']}",
            "permit": r["permit"]["permit_number"],
            "date": r["date"],
            "id": r["id_num"],
            "type": r["type"],
            "status": r["status"],
            "page": str(r["page_num"] or ""),
        }
        for r in records
    ]


def surprise_truth(path: Path) -> list[Row]:
    """What cases.py printed."""
    return [{**row, "place": f"{row['name']} {row['address']}"} for row in json.loads(path.read_text(encoding="utf-8"))]


def _load(folder: Path) -> dict[str, dict[str, Any]]:
    return {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.json"))}


def _table(titles: list[str], rows: list[list[Any]]) -> None:
    print("| " + " | ".join(titles) + " |\n|" + "---|" * len(titles))  # noqa: T201 - the output
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")  # noqa: T201 - the output
    print()  # noqa: T201 - the output


def weekly(results: Path, cases: Path) -> None:
    """The summary table of every current-layout report."""
    rows = []
    for tool in sorted(results.iterdir()):
        total, seconds, failed = Score(), 0.0, 0
        for stem, got in _load(tool).items():
            total.add(score_rows(weekly_truth(stem), read_table(got["pages"])))
            seconds += got["seconds"]
            failed += bool(got["error"])
        rows.append([tool.name, *vars(total).values(), failed, round(seconds, 1)])
    print(f"## Weekly reports ({cases.name})\n")  # noqa: T201 - the output
    titles = [
        "tool",
        "right",
        "wrong",
        "missing",
        "misfiled rows",
        "invented rows",
        "closures bad",
        "crashed",
        "seconds",
    ]
    _table(titles, sorted(rows, key=lambda r: (r[2] + r[3], r[-1])))


def _outcome(score: Score, error: str) -> str:
    if error:
        return "crash"
    if score.wrong or score.invented:
        return f"WRONG {score.wrong + score.invented}"
    return f"lost {score.missing}" if score.missing else "ok"


def surprises(results: Path, cases: Path) -> None:
    """Each surprise by each tool: ok, fields lost (seen as blank), or WRONG (a value that isn't what is printed)."""
    truths = {path.stem: surprise_truth(path) for path in (cases / "surprises").glob("V*.json")}
    names = sorted(truths, key=lambda n: int(n[1:].split("_")[0]))
    rows = []
    for tool in sorted(results.iterdir()):
        saved = _load(tool)
        cells = [
            _outcome(score_rows(truths[n], read_table(saved[n]["pages"])), saved[n]["error"])
            for n in names
            if n in saved
        ]
        rows.append([tool.name, cells.count("ok"), sum(c.startswith("WRONG") for c in cells), *cells])
    print("## The next surprise\n")  # noqa: T201 - the output
    _table(["tool", "ok", "wrong", *names], sorted(rows, key=lambda r: (-r[1], r[2])))


def damaged(results: Path, _cases: Path) -> None:
    """Each damaged copy: the same rows as the whole report, some lost, wrong, nothing, or a crash."""
    truth = weekly_truth("2026-11-22_2026-11-28_1e6428afa08a")
    rows, names = [], []
    for tool in sorted(results.iterdir()):
        saved = _load(tool)
        names = sorted(saved, key=lambda n: int(n[1:].split("_")[0]))
        outcomes = []
        for name in names:
            read = read_table(saved[name]["pages"])
            outcomes.append(
                _outcome(score_rows(truth, read), saved[name]["error"]) if read or saved[name]["error"] else "nothing"
            )
        rows.append([tool.name, *outcomes])
    print("## Damaged copies\n")  # noqa: T201 - the output
    _table(["tool", *names], rows)


def _holds(lines: list[str], fact: list[str]) -> bool:
    pattern = re.compile(".{0,40}?".join(re.escape(squeeze(part)) for part in fact))
    return any(pattern.search(lines[n] + "".join(lines[n + 1 : n + 2])) for n in range(len(lines)))


def others(results: Path, _cases: Path) -> None:
    """Other agencies' pages: facts whose parts came out together, in order, on one line or the next."""
    files = json.loads((Path(__file__).parent / "other_agencies.json").read_text(encoding="utf-8"))["files"]
    rows = []
    for tool in sorted(results.iterdir()):
        saved, cells, total = _load(tool), [], 0
        for name, about in files.items():
            pages = saved.get(name, {"pages": []})["pages"]
            lines = [squeeze("".join(text for text, _a, _b in line)) for page in pages for line in page]
            held = sum(_holds(lines, fact) for fact in about["facts"])
            total += held
            cells.append(f"{held}/{len(about['facts'])}" + (" crash" if saved.get(name, {}).get("error") else ""))
        rows.append([tool.name, total, *cells])
    print("## Other agencies\n")  # noqa: T201 - the output
    _table(["tool", "total", *files], sorted(rows, key=lambda r: -r[1]))


def _texts(got: dict[str, Any]) -> list[str]:
    return ["\n".join(" ".join(text for text, _a, _b in line) for line in page) for page in got["pages"]]


def details(results: Path, _cases: Path) -> None:
    """The detail pages of one report, through the project's own detail parser: violations word for word."""
    golden = json.loads((GOLDEN / f"{DETAIL_REPORT}.json").read_text(encoding="utf-8"))["inspections"]
    parser = InspectionReportParser(ROOT / "data" / "archive" / f"{DETAIL_REPORT}.pdf")
    keys = ("category", "item_title", "rule_description", "observation")
    rows = []
    for tool in sorted(results.iterdir()):
        saved = _load(tool)[DETAIL_REPORT]
        pages = [
            (n, text) for n, text in enumerate(_texts(saved), start=1) if n > 1 and "Inspection ID Number" not in text
        ]
        found = parser._parse_detail_pages(pages) if pages else {}  # noqa: SLF001 - the parser being fed
        tally: Counter[str] = Counter()
        for item in golden:
            block = found.get(
                f"{item['inspection_id_num']}_{'/'.join((*item['inspection_date'].split('-')[1:], item['inspection_date'][:4]))}"
            )
            got = Counter(squeeze("".join(v[k] for k in keys)) for v in (block or {}).get("violations", []))
            want = Counter(squeeze("".join(v[k] for k in keys)) for v in item["violations"])
            tally["right"] += (want & got).total()
            tally["not the same"] += (want - got).total()
            tally["footer inside"] += sum(bool(re.search(r"page\d+of\d+", text)) for text in got)
        rows.append([tool.name, tally["right"], tally["not the same"], tally["footer inside"], saved["seconds"]])
    print("## Detail pages (violations of one report)\n")  # noqa: T201 - the output
    _table(["tool", "right", "not the same", "page footer inside", "seconds"], sorted(rows, key=lambda r: -r[1]))


def legacy(results: Path, _cases: Path) -> None:
    """The two older layouts, through the project's legacy parser: inspections like today's reading of them."""
    rows = []
    for tool in sorted(results.iterdir()):
        cells = []
        for stem, got in _load(tool).items():
            want = parse_legacy(
                "\f".join(_texts(json.loads((results / "pdfplumber" / f"{stem}.json").read_text()))), stem
            )
            read = parse_legacy("\f".join(_texts(got)), stem)
            places = Counter((i.date, squeeze(i.name + i.address), squeeze(i.status), len(i.violations)) for i in want)
            same = (
                places
                & Counter((i.date, squeeze(i.name + i.address), squeeze(i.status), len(i.violations)) for i in read)
            ).total()
            cells.append(f"{same}/{len(want)}")
        rows.append([tool.name, *cells])
    print("## Older layouts\n")  # noqa: T201 - the output
    _table(["tool", *_load(results / "pdfplumber")], rows)


SETS = {
    "weekly": weekly,
    "surprises": surprises,
    "damaged": damaged,
    "others": others,
    "details": details,
    "legacy": legacy,
}


def main() -> None:
    """Print every table there are results for."""
    results, cases = Path(sys.argv[1]), Path(sys.argv[2])
    for name, show in SETS.items():
        if (results / name).is_dir():
            show(results / name, cases)


if __name__ == "__main__":
    main()
