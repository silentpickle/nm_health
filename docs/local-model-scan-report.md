# Ollama design-comment consolidation experiment

December 6, 2026 · repository baseline `fae16c0` · local Ollama `0.40.21`.

Gemma found useful rationale themes, but needed editor verification before any relocation. Its dead-code suggestions
were all incorrect. This trial supports local candidate extraction with review, not unattended code removal.

## Setup and coverage

Used the installed `gemma4:e4b` (Ollama ID `c6eb396dbd59`, listed size 9.6 GB), not a remotely hosted substitute.
Requests went to `http://127.0.0.1:11434/api/chat`; model calls stayed local. Options were temperature `0.1`, seed
`42`, `think: false`, non-streaming responses, 8,192-token context and 1,600 output-token limit in the accepted pass.
The report's timings come from measured responses; they are not a throughput benchmark.

The inventory covered 240 tracked files and found 1,368 comments/docstrings in supported source and configuration
files. It excluded tests, vendored complexity scripts and other file types. Python extraction used tokenization
and AST docstrings; JavaScript/CSS/shell/config extraction used a lightweight line scanner. The latter is heuristic,
not a complete syntax parser. A rationale filter selected 67 records for four batches of roughly 5.5 KB each.
Routine API descriptions and lint directives were filtered out. The filter can miss rationale without its keywords;
it is not an exhaustive architecture or dead-code audit.

Each accepted batch requested at most six decisions and three dead-code candidates using a constrained JSON schema.
All four returned complete, parseable JSON; every reported path and original line belonged to that batch's input.
They returned 24 decision candidates and three dead-code candidates in 28.58 seconds total, with 6,438 prompt tokens
and 1,724 generated tokens reported by Ollama. All four hit the six-decision cap, so candidate recall is unknown.
Original line references in the artifacts describe the pre-edit baseline, not the relocated files.

## What worked and what failed

| Observation | Consequence |
|---|---|
| Plain JSON mode repeated invented keys and exhausted the output limit | Rejected the output and retried with smaller inputs and a schema with bounded arrays. Two completed rejected batches are retained; interrupted trials are not included in successful timing. |
| The accepted pass recognized source precedence, positive evidence, static HTML and basemap boundaries | These themes helped organize the design documentation. |
| Every decision was marked `keep-local`, even long rationale blocks suitable for relocation | Treat disposition as a suggestion. The editor retained API contracts and local invariants while moving broader rationale. |
| “Never makes” an Internet Archive capture was interpreted as a nonfunctional feature | Rejected both related dead-code claims after checking the active lookup and save flow. |
| A docstring's example amendment date was interpreted as dead historical code | Rejected it after inspecting the arbitrary-date formatter. |
| Config comments about generated output became “config is not committed” | Corrected the scope: the generated database/site are uncommitted; `config.toml` itself is tracked. |
| The model grouped unrelated processing decisions too broadly | The editor split source precedence, evidence, identity and review aids into useful sections. |

A fifth, local consolidation request grouped the 24 candidates and rejected the three dead-code claims after being
supplied the verified corrections. It took 8.33 seconds, with 1,778 prompt tokens and 538 generated tokens. Agreement
after supplying the answer is not independent validation. Total accepted extraction plus consolidation time was
36.91 seconds; this excludes discovery, failed/interrupted trials, editing and checks.

## Changes and ownership

[DESIGN.md](DESIGN.md) keeps its two existing PDF/failure decisions and adds seven consolidated sections covering
source preservation, supplementary data, identity, positive evidence, usable HTML, basemaps and review aids. Existing
identity, news and assumptions documents remain the detailed references. Seventeen module docstrings and selected
rationale comments now point to the relevant decision; function contracts and algorithm invariants remain local.
The editor added supporting rationale from adjacent code, including identity, label parsing, map accessibility and
joining fragmented roads. Gemma did not independently discover every relocated block.

[DEAD_CODE.md](DEAD_CODE.md) records seven rows of editor-verified unused constants/imports, their evidence and
removal caveats, plus the rejected Gemma claims. No executable code was removed. Both the legacy parser and the
prototype CLI/web application remain reachable and are explicitly excluded from dead-code claims.

The reusable [local-design-scan skill](skills/local-design-scan/SKILL.md) captures the tested workflow and limitations.
It uses low temperature, bounded requests, source verification, separate dead-code reference checks and a report of
failures. It does not assume the requested model is installed or that schema-valid output is factually correct.
The validated skill is also installed at `~/.codex/skills/local-design-scan/SKILL.md`, available as `$local-design-scan`.

## Evidence and replay

- [Inventory counts and exclusions](local-model-scan/inventory.json)
- [Accepted extraction requests and raw responses](local-model-scan/results.json)
- [Rejected JSON-mode requests and raw responses](local-model-scan/rejected-trial.json)
- [Consolidation request and raw response](local-model-scan/consolidation.json)

These artifacts are unverified model output, retained to evaluate the experiment. They are not additional sources
of design truth. The accepted artifacts retain exact selected comments, original locations, prompts, options,
response bodies, completion reasons, token counts and timings. The full preliminary inventory was reduced to counts
to avoid duplicating source comments throughout the documentation.

To replay one accepted request against the installed local model from the repository root:

```python
import json
import urllib.request
from pathlib import Path

trial = json.loads(Path("docs/local-model-scan/results.json").read_text())[0]
request = urllib.request.Request(
    "http://127.0.0.1:11434/api/chat",
    data=json.dumps(trial["request"]).encode(),
    headers={"Content-Type": "application/json"},
)
with urllib.request.urlopen(request, timeout=300) as response:
    result = json.load(response)
assert result["done_reason"] == "stop"
print(json.loads(result["message"]["content"]))
```

Replaying uses the captured baseline input. A new repository scan needs a fresh inventory. A seed and temperature
do not guarantee identical output across model/runtime changes. Preserve multiline comments together in future
inventories: isolated continuation lines contributed to the scope mistake in the configuration finding.

## Verification

Python ASTs are unchanged after removing docstrings in all 17 modified Python files. JavaScript executable tokens
are unchanged in both modified JS files. Code pointers resolve to existing DESIGN headings. Documentation links,
required repository checks and skill validation are checked separately.

- Root Ruff lint/format, mypy (65 files), complexity, ShellCheck and npm formatting/lint/type checks passed.
- Main Python suite: **534 passed in 230.80 seconds**.
- Citymap Ruff lint/format, mypy (16 files), complexity, ShellCheck, 76 Python tests, npm formatting/lint/type
  checks and 15 JavaScript tests passed. Its first JavaScript attempt picked up Node 16; rerunning with an explicit
  Node 22 PATH passed. No repository runtime configuration was changed.
- Local document links, all 24 code-to-DESIGN pointers, model-output source locations, skill validation and
  `git diff --check` passed. The installed skill matches the repository copy.
- The standard gate initially stopped because PDF dependencies were missing from the local environment.
  `uv sync --locked` restored them; checks then ran against the locked environment. No lockfile changed.
- Existing advisory output remains: a feed nesting warning and an unused mypy section for `pypdfium2.*`.
