# Copyright (c) 2026 nm_health contributors
"""Each agency's download, cut to a few real inspections (tests/agency_samples), put back as `fetch` would save it."""

import csv
import gzip
import io
import json
import zipfile
from pathlib import Path
from typing import Any

SAMPLES = Path(__file__).parent / "agency_samples"


def _csv_bytes(rows: list[list[str]]) -> bytes:
    text = io.StringIO(newline="")
    csv.writer(text).writerows(rows)
    return text.getvalue().encode()


def _zip_bytes(members: dict[str, str]) -> bytes:
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return packed.getvalue()


def _file(name: str, content: Any) -> tuple[str, bytes]:  # noqa: ANN401 - a sample is any JSON
    if name.endswith(".zip"):
        return name, _zip_bytes(content)
    if name.endswith(".csv"):
        return name, _csv_bytes(content)
    if name.endswith(".html"):
        return name, str(content).encode("cp1252")
    if name.endswith(".json"):
        return name, json.dumps(content).encode()
    return f"{name}-0000000.json", json.dumps(content).encode()


def saved_sample(agency_id: str, folder: Path) -> Path:
    """Write the agency's sample into folder, gzipped under the names its reader looks for."""
    sample = json.loads((SAMPLES / f"{agency_id}.json").read_text(encoding="utf-8"))
    for name, body in (_file(name, content) for name, content in sample.items()):
        (folder / f"{name}.gz").write_bytes(gzip.compress(body))
    return folder
