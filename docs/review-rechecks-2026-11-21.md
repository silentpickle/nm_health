# Spec findings to revisit and recheck

These five items came from the first full review of local `main` at `64a048a`, on November 21, 2026.
They are investigation checkpoints, not approved changes to the site's interpretation of inspections.
The two Standards findings (archive retention on header errors and search plus status filtering) were fixed
separately. The five behaviors below were left unchanged.

Added to `main` on December 29, 2026 as written in November. The code has changed since, so recheck each before acting.

Use the committed sources to recheck each example before choosing a fix. Keep the distinction between a printed
permit's operational status, an inspection's result, and any claim about a business as a whole. In particular,
read [the earlier permit investigations](problem-cases.md#5-summary-table-rows-under-the-wrong-permit-handled-in-9dddd45)
and [the current assumptions](assumptions.md) before revisiting items 2 or 4.

## 1. Ordering same-day Journal results

**Example:** Cold Stone Creamery, 3222 Central SE, December 2, 2025. The saved Journal record is article
`2939327` in `data/news/links.jsonl`. Its usable results become:

| Inspection ID suffix | Result |
|---|---|
| `-9` | Conditional Approved |
| `-10` | Approved |

`news_fold.link_inspections` assigns the results in that order, but `signals.chronological` sorts the IDs as
text, so `-10` precedes `-9`. The place's latest result becomes Conditional Approved. Another example is Royal
Buffet, 6111 San Mateo NE, August 31, 2026 (`-6` Conditional Approved and `-13` Approved).

**Recheck:** Read those entries and their linked saved article copies. Run `news_fold.news_inspections` with
city-PDF coverage from `viewmodel.covered_days`, then `viewmodel.group_places`. Inspect each place's
`inspections`, `latest`, and strip cells. Keep the review date fixed at `2026-11-21` and the window start at
`2025-11-21` so the December example does not age out.

**Question to resolve:** Does the source support Approved as the last same-day result under the documented
untimed-order rule? If so, preserve that intended order through grouping and strip rendering without relying on
alphabetical synthetic IDs. Existing small examples in `tests/test_news_fold.py` do not cross a digit boundary.

**Code:** `nm_health/news_fold.py:link_inspections`, `nm_health/signals.py:chronological`.

## 2. Closure histories and different permits — recheck the prior investigation first

**Example:** QUICK TRACK 93, 2625 WYOMING BLVD NE, January 8, 2026. The
[January 4–10 report](../data/archive/2026-01-04_2026-01-10_ad9534c41b86.pdf), summary page 38, swaps the rows
under its food and retail permit headings. The earlier investigation used the inspection IDs and details to
establish PT0160313 as the food permit with a Closure result and PT0160314 as the retail permit with Approved.
This is already documented in [problem-cases.md, section 5](problem-cases.md#5-summary-table-rows-under-the-wrong-permit-handled-in-9dddd45).

On the reviewed public-site path, `place.closure_in_force` is true, but `place.spells` and the rendered place page
say **“Closed and reopened the same day: Approved.”** The later January 23 approval is feed-only and therefore
cannot support a public-site reopening claim.

**Recheck:** Build `site_html.site_data` from `rebuild` and the saved news links, with today fixed at
`2026-11-21`. For this place compare `signals.permit_of(i)` with the parser's `i.permit_number` (the summary rows
are swapped), then inspect `standing`, `closure_in_force`, `spells`, and `site_pages.place_page(...).body`.
Use the public path with `feed_details=False`; importing feed times changes the ordering being investigated.

Also recheck a synthetic history: PT1 closes October 1, PT2 passes October 2, PT1 passes October 3. At review time,
`closed_spells` ends the spell October 2 and the range reopening guard accepts it once PT1 eventually passes.
Compare standing results at the claimed reopening date, not just at the end of the entire history.

**Question to resolve:** Which closure/reopening statements can the printed records support? Reconcile the
contradictory output under the existing permit rules. Do not infer that one closed operation closes the whole
business, treat a different permit's pass as sufficient evidence, or undo the handling of misfiled summary rows.
The current range test `test_other_permit_passing_is_not_a_reopening` covers an ongoing closure, but not the
three-date example or the place-page wording.

**Code:** `nm_health/signals.py:closed_spells`, `nm_health/viewmodel.py:_still_closed`, `reopenings`.

## 3. Range pages when the newest week comes from the Journal

**Example:** A Journal summary is the only source for the newest week's closure and a description mentioning
live mice. `site_data` includes that inspection and its rodent tag. Nevertheless, `select_period` checks only
city PDFs for newest-date coverage. This week then takes pest citations from an older PDF, or shows none when
there is no PDF, and displays a banner claiming the statuses came from the city's inspection-status feed.

**Recheck:** Use `tests/test_news_fold.py`'s `link`, `RED_PLACE`, and `make_settings` helpers to construct a
Journal-only `SiteData` with `Rebuilt((), ())`. Add a description such as “Observed live mice in the kitchen” to
the entry with `dataclasses.replace`. Render `site_pages.week_page`. Compare its banner and pest section with
the place's tagged Journal inspection. Repeat with an older PDF present and with the Last month/All time pages.
This fallback is not exercised by today's newest week, which has a PDF.

**Question to resolve:** How should range pages identify Journal coverage and select its attributed pest
descriptions? The documented feed policy permits coordinates only; the banner should describe the actual source.
Preserve the rule that city PDFs take precedence over Journal entries for covered dates.

**Code:** `nm_health/viewmodel.py:select_period`, `nm_health/site_pages.py:BANNER`, `LONG_BANNER`, `_pest_section`.

## 4. Operational status stored in the database

**Example:** RED ROOF INN, permit PT0152707, October 28, 2026. The
[October 25–31 report](../data/archive/2026-10-25_2026-10-31_0e0b9708501f.pdf), page 30, and the parsed inspection
carry operational status Closed. After `database.write_database`, the permit row says Open. `_permit_id` inserts
the literal `Open` and updates only the permit type on conflict. CLI lookup and the local dashboard display this
stored status. The static site's quoted permit lines follow a separate path.

**Recheck:** Parse the report and inspect PT0152707's `operational_status`. Write a rebuilt database to a temporary
path, query `permits` for that number, then compare the CLI/dashboard display. Check another example, CATTLE TAGS
FOOD TRUCK/PT0156590 on December 17, 2025, as well as a permit whose printed status changes between reports.

**Question to resolve:** What should the database retain and display when operational status is absent or changes?
Keep the source's printed status distinct from the inspection result. Revisit the swapped-row cases in item 2
before copying parsed permit metadata indiscriminately. The immediate observation is a literal default overwriting
source meaning, not evidence that a business is currently open or closed.

**Code:** `nm_health/database.py:_permit_id`, `nm_health/cli.py:cmd_lookup`, `nm_health/web/static/app.js`.

## 5. Observations whose opening phrase is not recognized

**Example:** FROST, A GELATO SHOPPE-PT0160304, November 2, 2026, Imminent Health Hazard, in the
[November 1–7 report](../data/archive/2026-11-01_2026-11-07_6985a3f9280f.pdf), page 18. The inspector's statement
begins **“Facility had no hot water available at the time of inspection.”** `_violation_from` stores this in
`rule_description`, leaving `observation` empty because “Facility” is not a recognized observation prefix.

**Recheck:** Run `rebuild.parse_report` on that PDF. Inspect the hazard violation's `rule` and `observation`, then
render its place page. The ordinary observation quote is missing; the text survives under “Show everything the
report says.” Also inspect the November 12 NM Food Group Inc hazard description on page 19 of the
[November 8–14 report](../data/archive/2026-11-08_2026-11-14_1df0185914f7.pdf), which begins “Facility had ongoing
imminent health hazard of rodent infestation”. Its hazard violation has the same split problem, although another
violation already provides the place's rodent tag.

**Question to resolve:** How can the parser distinguish source observations from boilerplate across actual layouts
without merely adding one more opening phrase? Confirm that any change preserves the existing rule against
tagging boilerplate and corrective-action recaps as pest sightings. Recheck both display and observation-based
tagging; the original text has not been lost from the stored rule field.

**Code:** `nm_health/ingest/parser.py:_violation_from`, `nm_health/site_pages.py:_violation`, `nm_health/tags.py`.
