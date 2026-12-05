# Design decisions

Why the system is shaped the way it is. One section per decision; code points here with `# Why: docs/DESIGN.md#…`.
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
- **Everything else: text by position, artifacts dropped.** `page_texts` gives each page's lines top to bottom, with a
  blank line where the vertical gap is wider than half a line (the detail parser splits paragraphs on blank lines),
  and leaves out every `Artifact`-tagged object.

- **The pages must be the ones their footers declare.** Each page's own "Page N of M" (its decoration) must give its
  position; else the order can't be trusted. A zeroed page tree, for instance, makes pdfminer recover the pages
  scrambled, and detail blocks then land under the wrong inspection. In a current-layout report the total M must
  equal the page count, which catches a dropped last page. The older-layout Jan 27-31 2025 report has 32 pages that
  each say "of 33", so the total isn't checked there. In a tagged PDF, a page number printed as content (not marked
  as decoration) is refused too: it would end up inside observations. An untagged PDF makes no such promise.

**Rejected:**

- *pdftotext (poppler) + regexes on its layout text*, what we had. The row regex needed two or more spaces between
  columns, and the place header had to be the line just above the column header. It broke three times in two
  weeks: curly apostrophes, parentheses, then a page footer that landed between a place and its rows (Nov 22-28
  2026). It also silently dropped a row whose Page # cell was blank (Whataburger, Dec 30 2025), and wrote "Page 8 of
  22" into inspectors' observations.
- *pdfplumber with the same regexes*: its layout text spaces columns differently, so 11 of 16 reports misread.
  Swapping the extractor under spacing-sensitive regexes only moves the brittleness.
- *pypdf*: its layout mode places the footer exactly as pdftotext does. Its plain mode loses the columns.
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
original. Layout changes at the row level (`tests/test_summary.py`, R1-R6) must read right or refuse.

If a future report is not tagged, `table_rows` returns no rows. A dated current-layout report that reads no
inspections counts as unreadable (`rebuild.EMPTY_SUMMARY`), so the next section's alert names it rather than the site
showing an empty week. The one undated Feb 2025 report has no summary table at all and has always read none. It stays
as it is.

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

The summary reader still raises on a layout it does not know, rather than filing rows under the wrong place. Getting a
place wrong is worse than leaving a week out. What changed is the scope of a failure: one week, flagged, instead of
the whole site going stale. Before this (Dec 3-5 2026), one unreadable week kept every page frozen for three days.
