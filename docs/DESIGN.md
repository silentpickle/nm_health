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

## Only code that passed goes live

A push to `main` runs every check first (`site.yml` calls `ci.yml`) and publishes only if they pass. Before this
(Dec 17 2026) the checks and the publish ran side by side, so a failing push went live anyway.

- **New data doesn't wait for the checks.** The daily collector publishes at once, built with the last code that passed
  plus `main`'s newest `data/`. Building it from `main` would put failing code live a day late. The `passed` job
  records each passing commit as a GitHub deployment named `passed-code`; `scripts/passed_code.sh` reads it. Until one
  is recorded, `main` is used.
- **A failing push can also hold data in a new format.** The last good code then reads that data; a report it can't
  read is left off and flagged like any other.
- **Every pull request lists the pages it changes.** `scripts/compare_pages.sh` builds the live code and the new code on
  the same data and names the files that differ. It warns and doesn't block, because many changes are meant to change
  pages. It fails only when the new code can't build the site.
- **A new report without a test snapshot isn't a failure.** It is new data, and the page comparison covers it. Snapshot
  new reports when changing the reader (`UPDATE_GOLDEN=1 uv run pytest tests/test_summary_golden.py`). Failing on them
  kept the checks red for ordinary weeks, which would have hidden a real failure.

Rejected: requiring checks on the `main` branch itself. The daily collector pushes there directly, so it would need an
exception.

Sources: [site workflow](../.github/workflows/site.yml), [checks](../.github/workflows/ci.yml),
[page comparison](../scripts/compare_pages.sh).

## Each agency's words map to shared states

`nm_health/statuses.py` holds one table per agency: each status word it prints, the shared state that means (good
standing, fixes owed, failing, closed, no grade) and whether the doors are open, closed or unknown. The states come from
[Status flows](status-flows.md). Everything that asks "is this closed?" goes through the table, and pages still print
the agency's own word. Albuquerque's table is in that file; every other agency's is in its own module
([Many agencies, one database](#many-agencies-one-database)).

- **State and doors are separate.** Unsatisfactory is failing but open, and some agencies' words don't say whether a
  place may operate.
- **Exact words, not fragments.** This used to look for "closure" or "approved" inside the word, which reads the state's
  "Permit Suspended" as ungraded, not closed. Only case and spacing are ignored.
- **A word the table lacks makes its report unreadable** (`rebuild.status_problem`): that week is left off and flagged,
  as in the section above. Showing the place as ungraded could hide a closure. To fix it, add the word to the table.

Rejected: a settings file for the tables. A word's meaning is reviewed knowledge about an agency, not something to tune,
and in code the type checker covers it.

Sources: [status tables](../nm_health/statuses.py), [signals](../nm_health/signals.py),
[report gate](../nm_health/rebuild.py).

## Every citation gets one plain subject

`nm_health/agencies/subjects.py` says what each rule an agency cites is about: 16 subjects such as pests, handwashing
and food temperatures, or "not stated". Agencies print about 14,000 different wordings, but nearly all come from the
national Food Code or the checklist made from it. The pages show the subject beside the agency's own words, never
instead of them.

- **The rule's number decides first.** Most states keep the Food Code's section numbers. California's code has its own
  table, for Marin County, which prints numbers only.
- **Then the wording, by what it names first.** "Floors, walls, ceilings; removal of pests" is about the building. One
  subject each keeps the counts simple, and a dirty floor never counts as pests.
- **The rule, not the note.** A subject says what the rule covers, not what the inspector saw. The pest rules also cover
  door gaps, and the page says so. Inspectors' notes are not searched: "no roaches seen" would count as roaches.
- **Unknown stays unknown.** A wording no rule fits gets no subject, and `nm-health agencies sort` lists the commonest.
  Florida gives only counts, so its citations are "not stated".
- **Subjects are kept apart from the citations,** one row per different rule, so changed rules are applied to
  everything in seconds without loading any agency again.

Checked 2026-12-29 against 200 citations drawn at random and labelled without seeing the rules' answer: 96% agreed. Of
200 rare wordings, 82% did, before the mistakes found were fixed. The wordings used 100 times or more (94% of citations)
were read through and are pinned in `tests/golden/violation_subjects.tsv`.

The live site's own tags ([tags.py](../nm_health/tags.py)) stay as they are. They read Albuquerque's notes and tell
roaches from rodents.

Rejected: asking a language model for each wording. The answer couldn't be explained or repeated, and a new wording
would wait for a model.

Sources: [subject rules](../nm_health/agencies/subjects.py), [where they are kept](../nm_health/agencies/store.py).

## Many agencies, one database

`nm_health/agencies/` loads other agencies' published data into one SQLite file and serves pages from it on this
computer. Nothing in it touches the live site or its daily job.

- **One module per agency, one shared record.** A module says what to fetch, how to read it into a `Visit`, and what
  each result word means. Everything agency-specific stays there; the database and pages know only `Visit`.
- **Save first, then read.** `fetch` writes the download as it came, and replaces the last one only when complete.
  `load` reads the saved copy, so a reader can be fixed and rerun without asking the agency again.
- **Sources that answer a little at a time are asked once per record.** Rhode Island, the Hedgehog portals and Sword
  Solutions need thousands of small requests. Each answer is saved under a name that changes when the record can have
  changed (a place's last inspection date, or an inspection's own number), and a later fetch copies it instead of
  asking again. A stopped fetch continues the same way. The cost: an inspection the agency corrects afterwards keeps
  its first text here until its folder in `data/agencies/` is deleted.
- **One page a source can't serve doesn't end its fetch.** Rhode Island's server fails on the same few list pages every
  time. The fetch skips an address that still gives a server error after its retries, records it in the manifest and
  prints it; past `MOST_FAILED` of them it stops, because that is an outage. A refusal always stops it.
- **Sword Solutions is asked one day at a time.** Over a longer range its list drops some inspections of places that had
  more than one, with no sign of it. It also shuffles its order between pages, repeating a row and dropping another, so
  a day is read again until as many inspections have turned up as it has rows.
- **CDP's sites are walked like a visitor, and their rows are saved rather than their pages.** Every page is one form
  that remembers what it showed, so a button only works from the page it is on. The reader (`cdp.py`) uses `lxml`, a
  common HTML library, instead of patterns. A page is mostly form state, and holds inspectors' numbers and places'
  phones, so what is saved is the table's rows without those. The fetch stops when it holds another number of rows than
  the site counts, when a button shows another place or day than its row, or when an inspection counted with
  violations shows none (Sangamon County names those columns its own way, and read as clean until this check). All
  these counties and states share one server, so they are fetched one after another, never at once.
- **A dropped session is picked up again.** Salt Lake's part of the site names the session in every address and may drop
  it partway through an hours-long fetch. It then answers with an empty search page of a new session. Older pages still
  work under the new session's name, so the button is pressed again there. Any page that doesn't show the place or day
  asked for is treated like a lost connection: asked for again, and an error only if it stays wrong.
- **A lost connection is waited out for about six minutes** (`RETRY_WAITS`) before a fetch gives up.
- **The shared-site counties are asked a month at a time.** New inspections go on top of the list and push older ones
  to the next page. A closed month doesn't move while it is read.
- **Neither those counties nor Salt Lake County shows an inspection's number,** so an inspection is known by all its
  row shows: place, day, type, score and counts. If the agency changes a count, its violations are asked for again.
- **Six states share one search, asked a day at a time** (`state_searches.py`). A search never finds more than 500 and
  doesn't say when there were more; a day that reaches 500 stops the fetch. A day's list has every inspection made that
  day, not only each place's newest.
- **Those six sites need a visitor's name that starts with "Mozilla/5.0".** To any other they send a cut-down form whose
  search always fails. We send `Mozilla/5.0 (compatible; inspection-archiver/1.0)`, the form crawlers use, so the
  states still see who is asking.
- **Two licenses at one address are kept apart by order.** A hotel and its breakfast bar can share a name, address and
  day, and the list gives no number until a place's second inspection. The second is saved as number 2, with its own
  violations. North Dakota had 19 such rows in 12 months; dropping them as repeats would have lost their violations.
- **Their street and town stay one line,** because the page prints them with nothing in between. Search still finds the
  town. The page's own spacing is saved, should we ever learn to split it.
- **A search that hides its limit is split until every part is under it.** Philadelphia's stops at 100 places and
  inspectionsonline.us's at 1,000, neither saying so. A full Philadelphia day is asked again by type of place; a full
  inspectionsonline.us search by zip, plus one search for every other zip. A part that is still full stops the fetch.
- **A list can run ahead of the page it leads to.** Tulsa lists an inspection before the place's page shows it. The page
  is kept as it is under a name that says so (`forms.once_shown`) and asked for again on a later day.
- **inspectionsonline.us is asked only for places changed since the last fetch,** by the date its record changed. In a
  check of 24 places not changed since September 2026, none had a later inspection.
- **Scores an agency hides are not read.** They are in the page's code but not shown to visitors, so they aren't saved.
- **Closures told only in an inspector's comments count when the words are the agency's fixed ones.** DC's "SUMMARY
  SUSPENSION" does; anything else about closing is quoted without a result.
- **Alabama's places are known by name, street and town,** since the state prints no number. A closing joins a scored
  place only when name, street and zip agree.
- **An inspector's miscount doesn't lose a report.** DC, Kansas City and Clay County each print a count one short of
  the violations listed. Listing more than counted is accepted; listing fewer stops the download, since one may be
  missing.
- **A report that contradicts itself isn't shown as clean.** One Helena report counts a risk factor violation and then
  says "No Violations". It is kept, with a line saying a violation was counted and not described.
- **Dayton is searched day by day.** Its search lists a place once, whatever the range, so a long range hides older
  reports. A second report on the same day still wouldn't show; finding those takes a lookup per place and day, about 17
  hours more at the 10 seconds the site asks for, and none was seen.
- **Dayton's PDFs are read by their drawn boxes and ruled tables.** The items marked OUT must be the items written up,
  and the date, place and inspection numbers must match, or the report is set aside. `ohio_form.py` reads the state's
  form, which other Ohio counties may use too.
- **Fresno's paper forms aren't read.** They are handwritten, titled anything or nothing, and dated the day they were
  scanned, which can be a year after the visit. Placed by that date, an old one could hide a newer closure. The page
  says they exist.
- **Never half a week that looks clean.** Evansville publishes clean inspections and violations in separate PDFs. A week
  where the two can't be joined is left out, because its clean half alone would say nobody had violations.
- **Kentucky lists some buildings twice** (a school and its kitchen, a hotel and its pool) without saying which is
  which. They stay two places: merging them could show the pool's result as the kitchen's.
- **A place is its agency's number, unless the number is a stand-in.** Four Michigan counties type "PENDING", "555555"
  or nothing before a license is issued. A license seen with places that differ in both name and address joins
  nothing; those places are known by name and address, so one may appear twice once its real license arrives.
- **What vanishes from a source is kept only where the source forgets.** Eight sites show only the latest or recent
  inspections, and Salt Lake County's list of closures drops them. There, `history.py` carries what is gone into the new
  download, inside its folder so backups hold it too, and the page says the agency no longer lists it. Everywhere else
  an inspection that vanishes was withdrawn or corrected, so ours goes with it. Each agency says which it is
  (`rolls_off`). A second download shows which kind a source is: in Kentucky, 231 inspections of one week's 331 gone had
  a newer one at the same place.
- **A source that stops moving is named, not hidden.** `nm-health agencies quiet` lists those whose newest inspection
  was more than `quiet_days` old when we asked.
- **Shared software, separate agencies.** Two portals share the Hedgehog reader and four counties the Sword Solutions
  one, but each has its own id, caution and row, because each decides what its words mean.
- **An agency loads completely or not at all.** Its rows are replaced in one transaction and no other agency's change.
- **Left out and counted, never guessed:** a result word its table lacks, and a visit dated after the download (a typing
  slip). Places an agency made up to try its system are left out by name (`commands.MADE_UP`); three of Fresno's would
  have shown as closed. A row with too many cells stops the load, except in Las Vegas's file, which breaks on semicolons inside names.
- **Doors stay "unknown" unless the agency says.** Where a rule closes a place at some score (McKinney, Mobile County)
  but the data doesn't say it shut, it shows as failing and the page states the rule.
- **A closure is shown with the next result on file,** never as "closed now".
- **Private columns are never fetched** where the source lets us choose columns: owners, inspectors, phone numbers.
  Phone numbers and email addresses inside comments are removed on load.
- **SQLite now, Postgres later.** The queries are plain SQL that both run. The pages are a standard Python web app
  (WSGI), so any host can run them.
- **Certificates come from the `certifi` package** for these downloads. macOS's own list lacks the root that most
  open-data sites use. Checking is never switched off.

Albuquerque's rows come from the same function that builds the live site (`site_html.site_data`), so its places, web
addresses and results are the same in both.

Sources: [agencies](../nm_health/agencies/), [how to add one](agencies.md).

## Only food inspections

Some lists mix in swimming pools, hotels, trailer parks and tattoo studios without saying which is which. The rules
that tell them apart are in `agencies/not_food.py`.

- **What was cited decides.** Each program has its own form. In Kentucky's 14,563 visits with citations, none mixed
  the food form's items with another's, so a visit that cites only other items isn't a food inspection.
- **A name decides only when it's near certain:** tattoo and piercing, mobile home and trailer parks, and names that
  end in "pool". Of 391 cited places ending in "pool", 3 were food stands. In Kentucky a citation overrules the name.
- **A hotel with nothing cited stays,** since many serve breakfast. The agency's page says so.
- **Too many left out stops the load,** because it would mean the state reworded its food form.

Sources: [not_food](../nm_health/agencies/not_food.py), [Kentucky](../nm_health/agencies/kentucky.py),
[state searches](../nm_health/agencies/state_searches.py).

## The update run

`nm-health agencies update` fetches and loads every agency not asked in the last hours (`update_hours`). It is one
command with no schedule of its own, so a Mac, a server or a person can run it.

- **Many servers side by side, one agency at a time on each.** Agencies share a line when their last downloads came
  from the same domain, since "vtdoh" and "sddoh" addresses can be one machine. Grouping too much only costs time.
- **Each agency runs as a process of its own.** Whatever breaks there breaks alone. It is tried once more, going on from
  what it saved, after the server's others; then the run names it and ends with an error.
- **Longest ago first,** and those just fetched are passed over, so a stopped run goes on where it was.
- **A sudden loss is refused.** A broken source can answer politely with almost nothing. A load that would leave less
  than `least_share` of an agency's inspections stops, the old ones stay, and a person decides (`load --anyway`).
- **The two slowest wait a week** (`slow_hours`). Ventura County takes 13 hours and Oklahoma about 14, since neither can
  be asked for what is new.
- **One download per agency at a time,** held by a file lock: a second would move the first one's files away.

Run in full for the first time on 2026-12-29, on this Mac: 89 of 90 agencies updated in 14 hours, 57 of them in under
10 minutes each and all but Ventura County within 6 hours, the most a GitHub Actions job may take. It found three faults
that one download couldn't show. Oklahoma's fetch, stopped by a server error and resumed, had lost 54 of 76 counties: the
sudden-loss check kept the old ones, the fetch now takes a finished county's places along, and a county short of its own
count is never read. Kentucky and Beaumont replace a place's older inspection with its newer one, so they now count
among the sources that forget. After a change to a fetch, compare each agency's count of older inspections with the
one before: a small loss passes the check.

Rejected: threads in one process, because PDF readers would compete for one core and a crash would end the run.

Sources: [update](../nm_health/agencies/update.py), [commands](../nm_health/agencies/commands.py).

## One set of rules for every agency

Each inspection carries what its result means (`Inspection.means`), so the rules for closures, reopenings, failing
results and the year strip (`signals.py`, `viewmodel.py`) never ask which agency it came from. `agencies/shown.py`
turns database rows into those inspections, and the pages for every agency draw with the same code as the live site.

- **Albuquerque's words are the default,** because its reader and tests predate the others. Another agency's rows always
  bring their own meaning, so its "Approved" is never read by Albuquerque's table.
- **An agency's own order within a day wins** over the rule that a failure came before the pass (`Inspection.rank`).
- **No closure length for other agencies.** Albuquerque states one only when every day between is in a report on file.
  Other sources may not list every visit, so the page gives both dates and says the place may have opened sooner.
- **Only a result that lets a place operate ends a closure.** A follow-up with no grade doesn't.
- **An old closure is greyed in lists.** When a closure is a place's newest result and older than
  `closure_fresh_days`, the agency's word turns grey and the row says the place may be open again. Of 4,477 closures with
  a reopening on file, 87% had it within 14 days. Los Angeles County never publishes reopenings, so without this 364 of
  its places would look closed for months. The strip and the place's page keep the closure on its day.
- **Colours are explained where they are used.** One letter can mean different things: a B is good standing in
  Mississippi and fixes owed in South Carolina. Each result says what its colour means, `/colors` compares the letters,
  and a word its agency doesn't define (`Agency.undefined`) is marked as our reading.
- **An empty week reads "No inspection on file",** since some agencies show only closures or only the latest score.
- **No roaches-or-rodents marks for other agencies yet.** The reading was tuned on Albuquerque's notes, and a wrong one
  would accuse a place.
- **Albuquerque's pages stay as built.** They rest on weekly PDFs, page numbers and newspaper summaries no other agency
  has. The hosted app will serve that build beside the pages it draws, rather than draw it again from the database.

Sources: [shown](../nm_health/agencies/shown.py), [signals](../nm_health/signals.py), [pages](../nm_health/agencies/pages.py).

## Places by state and town

People look for a town, not an agency. So the pages for every agency go country, state, town, place, and every place
has a state and nearly all a town. `states.py`, `towns.py`, `asked.py`, `elsewhere.py` and `national.py` do this.

- **The state is the agency's,** not the address's. A Pittsburgh food truck inspected in New Jersey is listed in New
  Jersey, where its results come from.
- **A town is read off the address where the agency runs street and town together** (Pennsylvania, Phoenix, Arkansas and
  six more). A town is the longest ending that, among the addresses of one zip, mostly follows the end of a street.
  Tried on 224,000 addresses in eight sources that do name the town, it was right for 97 to 99%, wrong for 0.1 to 2.2%,
  and gave none for the rest (2026-12-29).
- **No town beats a wrong one.** When nothing shows where the street stops, the address stays whole and the place is
  found by its words. Anne Arundel County and Evansville give no town at all.
- **One key per town** (`towns.key`): "St. Louis", "ST LOUIS" and "Saint Louis" are one page, shown as most of its places
  write it.
- **A search ends in its town.** "waffle house charlotte nc" is a name, a town and a state. Only the end counts, so
  "buffalo wild wings" stays a name. The town's places come first and the other matches follow, so a wrong guess hides
  nothing. Two letters are a state only after one of its towns: "take me in" isn't Indiana.
- **A big city we lack is named before any result,** with who inspects there and where to look. The 200 biggest metros
  and their agencies come from the research tables in `docs/`, named in `config.toml`. A city is ours when a loaded area
  names it or it has 20 places; fewer are food trucks from a county next door (Boise has 9, while Kiryas Joel, a village
  that is ours, has 32). What we say never suggests that
  an agency hides anything ([no-results.md](no-results.md)).

Rejected: a downloaded list of the country's towns. Mailing addresses use post offices' names, not the census's, and the
addresses already show them. Rejected: showing only the town's places, since "Cafe Paris" may be a name.

Sources: [towns](../nm_health/agencies/towns.py), [search](../nm_health/agencies/asked.py),
[what we lack](../nm_health/agencies/elsewhere.py), [pages](../nm_health/agencies/national.py).

## Ventura's search finds letters anywhere in a name

Its answers stop at 50 places, and a full zip can't be split by how names start, as Everett's can: "A" also finds "3
AMIGOS". So each letter is asked for; a name with any letter whose answer wasn't full is then found. Names left over hold
only full letters, so pairs of those are asked for, then three letters made of two full pairs, until nothing is full.
Rejected: `%` as a wildcard, which the search honours but doesn't offer.

## Ventura's closures are violation codes

Ventura County runs the same Envision Connect pages as Snohomish County, so it uses the same reader. It gives no overall
result, but records a suspension (9998), an owner's own closure (9990) and a reinstatement (9994) as numbered entries
among the violations, each with the county's own sentence, and its page highlights them. Those numbers decide the result
([closures](https://rma.venturacounty.gov/divisions/environmental-health/food-facilities-closures/); the sentences are on
any detail page). A number starting 999 that we don't know makes a result no status table lists, so loading leaves the
inspection out by name rather than showing it as open. Rejected: the county's two closure lists, which hold one year and
give no number to join on except through the permit.

## Downloads are backed up outside Git

Other agencies' downloads are too big for GitHub ([expansion-plan.md](expansion-plan.md#hosting)), so
`nm-health agencies backup` copies each finished one to Cloudflare R2.

- **One bucket for this project and nobody else.** Other projects share the Cloudflare account, so the bucket is named
  after the project and our key opens only this bucket. One shared bucket with a folder per project was turned down: one
  wrong path there writes over another project's files.
- **Nothing in it can be changed or deleted.** A lock covers the whole bucket, whichever project or key asks. Each
  download is stored under its own time, so a later one never needs an old name, and an upload also asks R2 to refuse if
  the name is taken.
- **One file per agency per download,** a plain tar of files that are already compressed. Thousands of small files would
  be slow to copy and to bring back.
- **Checked both ways.** Each file must match the checksum taken when it was downloaded, before it goes in and after it
  comes back. A locked copy of a damaged file would stay damaged.
- **The lock means the bucket only grows:** about 0.25 GB each time every agency is downloaded and backed up. The first
  10 GB are free.

Sources: [backup](../nm_health/agencies/backup.py), [how to use it](backups.md).

## Preserve sources before interpreting them

Archive every distinct PDF without parsing it: an unreadable report today may be readable with a later parser.
The city overwrites one URL weekly, so daily collection catches amendments as well as the next report. Filenames
`<week_start>_<week_end>_<sha256[:12]>.pdf` preserve amended copies beside originals, and `manifest.jsonl`
retains where and when each file was seen.

A report whose first page can't be read, or whose header prints a date that doesn't exist, is saved as
`unknown-week_<day seen>_<sha256[:12]>.pdf`. Naming it can wait; the city's only copy is gone in a week. The build then
names the file as unreadable, or lists it with its week not stated.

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

An agency's report released on a public records request counts as a published source once the site hosts it, labelled as
released on request (David, 2026-12-21). NMED, which inspects Rio Rancho, posts no results, so the alternative was to
wait for a newspaper list or a state website. A reader can still check the document itself and request the same one.
Nothing uses this yet; the plan is in [Status flows](status-flows.md#what-rio-rancho-would-take).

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
