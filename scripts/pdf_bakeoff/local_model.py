# Copyright (c) 2026 nm_health contributors
"""A local language model as the reader (Ollama): the page's text or picture in, rows out in a fixed schema.

    python scripts/pdf_bakeoff/local_model.py MODEL text|image OUT_DIR [--pages N] FILE.pdf...

Saves what adapters.py saves, as tool llm-<mode>-<model>, so score.py scores it. Every value must also be printed in
the PDF's own text (letters and digits); a row holding one that isn't is dropped and counted in "unproven".
"""

import argparse
import base64
import json
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

URL = "http://127.0.0.1:11434/api/chat"
DPI = "150"

SEED = 7
MOST_TOKENS = 6_000  # about 40 rows; a model that repeats itself is cut off here, and its page counts as unread
TIMEOUT_SECONDS = 900
KEYS = ("place", "permit", "date", "id", "type", "status", "page")
TITLES = ("Inspection Date", "Inspection ID Number", "Inspection Type", "Inspection Status", "Page #")
SCHEMA = {
    "type": "object",
    "properties": {
        "inspections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {key: {"type": "string"} for key in KEYS},
                "required": list(KEYS),
            },
        }
    },
    "required": ["inspections"],
}
PROMPT = """This is one page of a health department's weekly summary table. Each place has a black heading "NAME - \
ADDRESS", then a permit line, then one row per inspection. Give every inspection row on the page, in order. Copy each \
value exactly as printed; never fix, guess or fill in. "place" is the whole heading above the row; "permit" is the \
permit number above the row; use "" for anything the page doesn't print. A page may start in the middle of a place."""


def _pages(pdf: Path, count: int, folder: Path, mode: str) -> list[dict[str, Any]]:
    if mode == "image":
        subprocess.run(["pdftoppm", "-r", DPI, "-png", "-l", str(count), str(pdf), str(folder / "p")], check=True)
        images = [base64.b64encode(path.read_bytes()).decode() for path in sorted(folder.glob("p*.png"))]
        return [{"role": "user", "content": PROMPT, "images": [image]} for image in images]
    return [{"role": "user", "content": f"{PROMPT}\n\n{text}"} for text in _text(pdf, count) if text.strip()]


def _text(pdf: Path, count: int) -> list[str]:
    command = ["pdftotext", "-layout", "-l", str(count), str(pdf), "-"]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.split("\f")


def _ask(model: str, message: dict[str, Any]) -> list[dict[str, str]]:
    options = {"temperature": 0, "seed": SEED, "num_predict": MOST_TOKENS}
    body = {
        "model": model,
        "messages": [message],
        "format": SCHEMA,
        "stream": False,
        "think": False,
        "options": options,
    }
    request = urllib.request.Request(URL, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - Ollama on this machine
        answer = json.load(response)
    if answer.get("done_reason") == "length":
        return []
    rows: list[dict[str, str]] = json.loads(answer["message"]["content"])["inspections"]
    return rows


def _letters(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _lines(row: dict[str, str]) -> list[list[tuple[str, float, float]]]:
    """The row as the table prints it, for the neutral reader."""
    visit = [row[key] for key in ("date", "id", "type", "status", "page")]
    printed = [[row["place"]], list(TITLES), [f"X (Permit # - {row['permit']})"], visit]
    return [[(cell, float(n), float(n)) for n, cell in enumerate(cells) if cell] for cells in printed]


def read(model: str, mode: str, pdf: Path, count: int) -> dict[str, Any]:
    """One PDF, page by page; a page may continue the last page's place."""
    start, printed, pages, unproven = time.perf_counter(), _letters("".join(_text(pdf, count))), [], 0
    with tempfile.TemporaryDirectory() as folder:
        for message in _pages(pdf, count, Path(folder), mode):
            rows = _ask(model, message)
            proven = [row for row in rows if not printed or all(_letters(value) in printed for value in row.values())]
            unproven += len(rows) - len(proven)
            pages.append([line for row in proven for line in _lines(row)])
    return {"seconds": round(time.perf_counter() - start, 1), "error": "", "pages": pages, "unproven": unproven}


def main() -> None:
    """Read each PDF named on the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model")
    parser.add_argument("mode", choices=("text", "image"))
    parser.add_argument("out", type=Path)
    parser.add_argument("pdfs", type=Path, nargs="+")
    parser.add_argument("--pages", type=int, default=1)
    args = parser.parse_args()
    folder = args.out / f"llm-{args.mode}-{re.sub(r'[^a-z0-9.]+', '-', args.model.casefold())[:24]}"
    folder.mkdir(parents=True, exist_ok=True)
    for pdf in args.pdfs:
        result = read(args.model, args.mode, pdf, args.pages)
        (folder / f"{pdf.stem}.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        print(folder.name, pdf.stem, result["seconds"], "unproven", result["unproven"], flush=True)  # noqa: T201


if __name__ == "__main__":
    main()
