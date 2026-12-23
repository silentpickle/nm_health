# Design decisions

Why the system is shaped the way it is. Related rationale is consolidated here; code points here with
`Why: docs/DESIGN.md#…`. Function contracts, type annotations and local algorithm invariants stay beside the code.
Edit a section in place when the decision changes.

## Reading the PDFs

All PDF reading goes through `nm_health/ingest/pdf_pages.py`, using pdfplumber (MIT, jsvine/pdfplumber). Nothing else
opens a PDF.

**The city's PDFs are tagged.** They are exported from Word (Acrobat PDFMaker). So they carry a structure tree (table
→ rows → cells, paragraphs), and they mark page decoration, such as the "Page 3 of 22" footer, as `Artifact`. We read
what the document declares instead of guessing from the look of text lines:

- **Summary table: from the tags.** `table_rows` returns each tagged table row as a list of cell strings. It walks
  the whole document's tag tree from its root: pdfplumber's per-page reader crashes (a TypeError on a null entry) on
  any copy that pypdf or PDFium has re-saved. The summary reader (`nm_health/ingest/summary.py`) classifies whole
  rows: column header, place, permit, inspection. It reads an inspection's cells by the column header's titles, so
  an inserted or reordered column reads right. Spacing, line wrapping and page breaks don't matter. A footer can't
  come between a place and its column headers, because the footer isn't in the table.
- **Every summary row is accounted for.** A row is text, a column header, a permit or an inspection. Any other row is
  set aside and named (next section), since passing it over could lose a closure. Text just above a column header *or a
  permit* names the place: the Dec 13-19 2026 report printed STRIPES BURRITO CO without its column header, and its
  inspection would have been filed under STRIPES BURRITO LLC, the place above. A row must have as many cells as its
  header: some programs leave an empty cell out of the tags, and every later value then shifts into its neighbour.
- **The name ends at a dash with a blank beside it and a street number after it**, whichever dash it is. None, or two,
  and the place is set aside, not guessed. On the status feed's 3,950 places (name and address in separate fields)
  that splits 3,946 right, none wrong and refuses 4. "The first dash before a digit" gets 21 wrong.
- **The report checks itself.** Each inspection's detail block repeats its place and result by its ID. An inspection
  filed under a place its own block doesn't name (street number, street, first word of the name), or a closure on only
  one of the two pages, is set aside (`nm_health/ingest/crosscheck.py`). So is a detail block the table has no row for,
  when there are more blocks than rows.
- **Everything else: text by position, artifacts dropped.** `page_texts` gives each page's lines top to bottom, with a
  blank line where the vertical gap is wider than half a line (the detail parser splits paragraphs on blank lines),
  and leaves out every `Artifact`-tagged object.

- **The pages must be the ones their footers declare.** Each page's own "Page N of M" (its decoration) must give its
  position; else the order can't be trusted. A zeroed page tree, for instance, makes pdfminer recover the pages
  scrambled, and detail blocks then land under the wrong inspection. In a current-layout report the total M must
  equal the page count, which catches a dropped last page. The older-layout Jan 27-31 2025 report has 32 pages that
  each say "of 33", so the total isn't checked there. In a tagged PDF, a page number printed as content (not marked
  as decoration) is refused too: it would end up inside observations. An untagged PDF makes no such promise.

**Rejected** (25 tools were compared in December 2026; scores and reasons in [PDF reading](pdf-reading.md)):

- *A different library.* PDFium's tag interface is as right and 20 times faster, but takes about 75 lines of C calls to
  use. No past failure would have been prevented by swapping libraries: 3 of 13 were page footers, which the tags
  already cure, and the other 10 were our own reading of correct text.
- *pdftotext (poppler) + regexes on its layout text*, what we had. It broke three times in two weeks: curly
  apostrophes, parentheses, then a page footer between a place and its rows (Nov 22-28 2026). It also silently dropped a
  row whose Page # cell was blank (Whataburger, Dec 30 2025).
- *Table finders, layout models, OCR and local language models*: slower, heavier, and each gets some rows wrong or loses
  them here.
- *An address parser (usaddress, libpostal) to split the name*: both guess, and are wrong more often than the dash.
- *Tags for the detail pages too*: Word's auto-tagging there is out of order (observations before their bullet,
  headings repeated). The same goes for content-stream order (`use_text_flow`). Position order is right on those pages.
- *Cropping a bottom margin*: an observation's last line can share the footer's baseline.

**Known quirks, handled where they surface:**

- One untagged value: Dank Grocery's Page # "6" (Dec 2025) is printed but carries no tag, so its summary page is
  unknown. Its detail page is still found, and the site's link uses that.
- Tight kerning in the Oct 2025 report reads "Vi olation:"; the heading match allows a space inside the word.
- Letter-spaced headings ("CAVEMAN  BURGERS") are compared with whitespace collapsed.

**Cost:** pdfplumber is pure Python, several times slower than poppler. Each reading is cached per process, keyed by
path, size and modification time. The site build takes about a minute; the test suite about four.

**Tested against damage** (`tests/test_fault_injection.py`): 18 damaged copies of a real report go through the real
rebuild. Truncated, empty, an HTML page, password-locked, tags stripped or emptied, footer not marked as decoration,
first, last or detail pages dropped, pages reversed or duplicated, rotated, scanned to images, 20 KB zeroed, file
missing. Each must be skipped with its reason; the two plain re-saves (pypdf, PDFium) must read exactly as the
original. Layout changes at the row level (`tests/test_summary.py`, `tests/test_set_aside.py`) must read right, be set
aside, or refuse.

Sources: [PDF reader](../nm_health/ingest/pdf_pages.py), [summary reader](../nm_health/ingest/summary.py),
[cross-check](../nm_health/ingest/crosscheck.py), [detail parser](../nm_health/ingest/parser.py).

If a future report is not tagged, `table_rows` returns no rows. A dated current-layout report that reads no
inspections counts as unreadable (`rebuild.EMPTY_SUMMARY`), so the next section's alert names it rather than the site
showing an empty week. The one undated Feb 2025 report has no summary table at all and has always read none. It stays
as it is.

## One odd row never hides the week

A row or place that can't be read for sure is **set aside**: kept off every list and count, and shown on the page as
the city printed it, with its results. The rest of the week shows as usual. Before this (Dec 2026), one missing space
hid 51 inspections and two closures.

- What is set aside is a `SetAside` (the place as printed, its rows as printed, and why). A bad place row takes all its
  rows with it; a bad inspection row goes alone.
- The time-range pages whose dates touch the report print it above the lists and count its closures. If it may be about
  a place we know, that place's own page says so, since the status shown there may no longer be the latest.
- It is listed in `unreadable_list`, so the site run still fails after deploying and the daily alert opens an issue.
- The whole report is refused when the damage has no clear edge: a row before any place or column header, a column
  header missing a title, or more than a quarter of the inspections in doubt (`parser.SET_ASIDE_SHARE`): that is a new
  layout, not an odd row.

Getting a place wrong is still worse than leaving it out. This changes only how much is left out.

Sources: [summary reader](../nm_health/ingest/summary.py), [detail parser](../nm_health/ingest/parser.py),
[notice](../nm_health/site_aside.py).

## One bad report never stops the site

`rebuild.read_report` first checks the file is there and its pages are in their declared order (`file_problem`). Then
it catches the two errors that mean "this PDF can't be read as we expect" (`SummaryLayoutError`, `UnreadablePdfError`,
which also covers a failure inside pdfplumber's tag reader) at the one call that parses it. It logs them and returns the report as `unreadable`, with its
`problem`. The run goes on with every other report.

- The site counts only readable reports as on file (`viewmodel.readable`). A skipped week reads "No report on file",
  never as a quiet week, and closures spanning it claim no length.
- `nm-health site` writes the skipped reports, one `file: why` per line, to `config.toml [paths] unreadable_list`.
- `site.yml` deploys anyway, then its `unreadable` job fails the run and lists the reports. `collect.yml`'s alert
  opens (or comments on) the "Daily collect is failing" issue.

The summary reader still raises on a layout it does not know, rather than filing rows under the wrong place. What changed is the scope of a failure: one week, flagged, instead of
the whole site going stale. Before this (Dec 3-5 2026), one unreadable week kept every page frozen for three days.

Sources: [report rebuild](../nm_health/rebuild.py), [view model](../nm_health/viewmodel.py),
[site workflow](../.github/workflows/site.yml).

## Preserve sources before interpreting them

Archive every distinct PDF without parsing it: an unreadable report today may be readable with a later parser.
The city overwrites one URL weekly, so daily collection catches amendments as well as the next report. Filenames
`<week_start>_<week_end>_<sha256[:12]>.pdf` preserve amended copies beside originals, and `manifest.jsonl`
retains where and when each file was seen.

Rebuild derived inspections from those sources, oldest report first. A later report wins for the same `(ID, date)`;
old routine IDs reuse permit numbers, so ID alone is insufficient. Keep the first reported status in `amended_from`
when a later report changes it. Derived database and site output are rebuildable, not committed sources.

Sources: [archive](../nm_health/archive.py), [rebuild](../nm_health/rebuild.py),
[daily collection](../.github/workflows/collect.yml).

## Published sources outrank supplementary data

Weekly PDFs supply the published inspection record. The status feed adds map coordinates; audit mode may also add
feed counts, times and feed-only inspections so they can be compared against the PDFs. Audit enrichment does not
change the public source policy.

News summaries fill weeks whose PDF is absent, with the PDF always taking precedence. Keep citations and quoted
newspaper descriptions distinct from inspectors' notes. Coverage is recalculated when links are read, so recovering
a PDF automatically retires overlapping news entries without deleting the saved record. The detailed coverage,
attribution and capture rules live in [News links](news-links.md#the-rule-a-county-report-always-wins).
The original `news_fold` module comment recorded a comparison of Jan 4–10 and Sep 20–26, 2026: all 113 entry-days
matched city statuses. That is historical supporting evidence, not a guarantee for future articles.

Sources: [feed merge](../nm_health/rebuild.py), [news records](../nm_health/news.py),
[news folding](../nm_health/news_fold.py).

## Place identity follows the records

The normalized name-and-address key stays compatible with the prototype store so the CLI and site agree.
A rename creates another key; grouping may join those keys when the records support it. Shared permits at the same
address provide evidence; fuzzy name similarity and the status feed do not decide identity. Show the title from
the latest report while keeping the earliest key's published slug stable. The matching rules and ambiguous cases
remain in [Place identity](place-identity.md), rather than duplicating them here.

Source: [identity](../nm_health/identity.py).

## Claims require positive evidence

A missing pest citation does not certify a pest-free place. Signals describe what inspections positively show,
not what they omit. Tagging reads violation headlines, observations and inspector-filled fields, rather than rule
boilerplate: generic instructions about insects or removing dead pests do not establish a sighting.

Inspector-filled fields outrank free text for pest state; otherwise the form's stock trap wording can override a
field that actually reports droppings. Keep the individual pattern exclusions and state precedence beside the rules.
Observation fields are split by known, case-sensitive labels, longest first, because forms run labels together.
`Current Status` is intentionally excluded: it indicates a following inspection's header leaking into the text.

Sources: [signals](../nm_health/signals.py), [tagging](../nm_health/tags.py),
[observation fields](../nm_health/details.py).

## HTML remains usable without scripts

Plain HTML supplies the readable record and place links; JavaScript adds search, filters, strips and the map.
PDF text is untrusted: escape it for HTML and redact inspector text before publication. Map dots are excluded from
the accessibility tree and tab sequence because thousands of focusable dots impede navigation; the Places page
provides the named links instead. Status uses words and shapes alongside placard colours, so colour is not the
only cue. Turquoise is reserved for navigation.

Sources: [site builder](../nm_health/site.py), [shared browser code](../nm_health/site_static/shared.js),
[map accessibility](../nm_health/site_static/map.js), [styles](../nm_health/site_static/style.css).

## Basemap processing stays bounded and independent

The map builder knows roads, water and a city boundary; callers supply the meaning of their points. The renderer
uses a self-hosted GeoJSON file and inline SVG, without tiles or runtime dependencies. Keep the package's renderer
copied from its source during site builds so a second implementation cannot drift.

Clip Overpass's whole ways and relations to the requested box: a touching river may otherwise extend hundreds of
kilometres beyond it. Join fragmented ways before simplification so RDP sees a whole road and retains fewer points
and tiny pieces; joining also reconstructs multipolygon rings. Compact GeoJSON retains one feature per line to
balance file size with readable diffs.

The uncontrolled network boundary belongs in `overpass`: retry rate limits and gateway timeouts with backoff and
turn other failures into contextual `OverpassError`s. Keep geometry invariants, attribution requirements and wheel
interaction contracts beside their implementations and in the [package documentation](../packages/citymap/README.md).

Sources: [clipping](../packages/citymap/src/citymap/clip.py),
[joining](../packages/citymap/src/citymap/merge.py),
[fetching](../packages/citymap/src/citymap/overpass.py),
[serialization](../packages/citymap/src/citymap/writer.py).

## Audits and model opinions remain review aids

The audit reports disagreements without failing the build: city records can contradict themselves and require
human judgment. It reads permit status text independently because the parser fills a missing status with `Open`;
that default must not become evidence of the city's words. Assumptions remain in [Assumptions](assumptions.md).

A spot-check prints a packet locally; it does not send it to a model. It includes hard cases and an ordinary place,
numbered claims from the same functions that publish the site, and redacted inspector text. The `judge` command
separately requests typed second opinions about long-standing closures, which can mean a missing reopening record
or a permanent shutdown. Non-food-only businesses can be ruled out by name. Judge results are cached for the audit,
and never reach the public site. The command runs `agy` in print mode with a JSON schema, requires the user's
login, and is run locally with `nm-health judge`; commit the configured `[judge] cache` for the audit to read.

Sources: [audit](../nm_health/audit.py), [spot-check](../nm_health/spotcheck.py), [judge](../nm_health/judge.py).
