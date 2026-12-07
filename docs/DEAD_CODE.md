# Dead-code candidates

Reviewed December 6, 2026 at baseline `fae16c0`. No executable code was removed. These are repository-static
findings, not proof that downstream consumers never import a symbol. Recheck references before removal.

## Unused within this repository

| Location | Candidate | Evidence and next step |
|---|---|---|
| [config.py](../nm_health/config.py) | `DEFAULT_POLL_INTERVAL` | Defined from `NM_HEALTH_POLL_INTERVAL`; no tracked caller reads it. Scheduling now lives in collector scripts/workflows. Check external consumers before removing the setting. |
| [config.py](../nm_health/config.py) | `HTTP_USER_AGENT` | Defined from `NM_HEALTH_USER_AGENT`; no tracked caller reads it. The active pipeline reads `Settings.user_agent`. Check external consumers before removing it. |
| [cli.py](../nm_health/cli.py) | Imported `DB_PATH` and `CABQ_INSPECTION_PDF_URL` | Each appears only in the import in this module, suppressed by `noqa: F401`. `DB_PATH` itself remains live in `LocalStore`; remove only the unused CLI bindings. |
| [config.py](../nm_health/config.py) | `CABQ_INSPECTION_PDF_URL` | Its only tracked importer is the unused CLI binding above. The pipeline uses `Settings.report_url`; check external consumers before removing the constant. |
| [local_store.py](../nm_health/db/local_store.py) | Imported `Tuple` | No annotation or expression uses this binding; the grouped import suppresses `F401`. Other imported types remain live. |
| [parser.py](../nm_health/ingest/parser.py) | Imported `Optional` | Appears only in the import; `noqa: F401` suppresses it. Keep the other used type bindings. |
| [server.py](../nm_health/web/server.py) | Imported `Optional` | Appears only in the import, suppressed by `noqa: F401`. |

Evidence method: search tracked Python, JavaScript, configuration, workflow, shell and documentation files for exact
symbol references, then inspect the owning module and its callers. Generated scan artifacts are excluded from the
reference search because they quote the symbols being investigated. These candidates were found by the editor's
reference checks, not by Gemma's comment classification.

## Rejected model candidates

| Gemma suggestion | Verification |
|---|---|
| Internet Archive fields / lookup commands are placeholders because they “never make” a capture | Incorrect. [snapshot_url and archived_lines](../nm_health/news_commands.py) actively look up existing captures and save discovered URLs. Not creating captures is an intentional boundary. |
| `Amended Sep 28, 2026` in [site_pages.py](../nm_health/site_pages.py) is dead historical code | Incorrect. It is a docstring example for `amended_words`, which formats arbitrary input dates and preserves malformed date text. |

The prototype CLI, `LocalStore`, web server and browser assets remain reachable through `nm-health serve`.
`legacy_parser` is called by `rebuild.parse_report` for older report layouts. Their names and age do not make them dead.
The local-model experiment, its coverage limits and raw evidence are in [the scan report](local-model-scan-report.md).
