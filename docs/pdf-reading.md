# Reading PDFs: what works, what doesn't, and what to use

December 23, 2026. 25 tools were run in 41 ways, plus a local language model, on this site's reports and seven PDFs
from six other agencies. Nothing here is from memory. The scripts are in `scripts/pdf_bakeoff/` ([run it
again](#run-it-again)).

## The recommendation

**Keep pdfplumber and the PDF's own tags. The library was not the problem. How we made sense of its output was, and
one odd row should never have been able to hide a week.** So the fix is four habits, not a new tool:

1. **Read what the document declares** (its tags), so columns, wrapped lines and page footers sort themselves out.
2. **Account for every row.** A row we don't recognise is an alarm, never something to pass over.
3. **Make the document check itself.** The report prints each inspection twice, in the table and on its own page. If
   the two name different places, or only one says "Closure", don't trust that row.
4. **Fail small and out loud.** Set aside the one row in doubt, show it on the page as the city printed it, count its
   closures, and open an issue. Show the rest of the week.

All four are built. On 18 made-up surprises, the old reader refused 7 weeks and got 2 wrong without a word, one of them
losing two closures. The new one gets **none wrong** ([table](#the-next-surprise)). That isn't a blind score: two of
the fixes (counting cells, wrapped text) came from seeing the old reader fail on these. The next real surprise may
still be one we didn't think of, which is what setting rows aside is for.

If speed ever matters, PDFium's tag interface read all 15 reports just as correctly in 2 seconds, against 31. It needs
about 75 lines of C calls. It isn't worth it at one report a week.

## Why it kept breaking

Every failure on record, by the layer it happened in. Different layers need different cures.

| When found | What went wrong | Layer |
|---|---|---|
| Nov 9 | Page column printed "4", not "Pg. 4": three reports read as zero inspections | 3 |
| Nov 9 | Page footers ended up inside violations | 1 |
| Nov 9 | The next place's heading ended up inside a violation | 2 |
| Nov 9 | Several bullets collapsed into one violation | 2 |
| Nov 10 | A stray dot before "Violation:" hid a violation | 3 |
| Nov 10 | Hyphenated permit number: a place got another business's permit | 3 |
| Nov 12 | Curly apostrophe: rows filed under the place above | 3 |
| Nov 28 | Parentheses in a name stopped the site | 3 |
| Dec 5 | A page footer fell between a place and its rows; the site froze for three days | 1 |
| Dec 5 | Footers in inspectors' notes again | 1 |
| Dec 5 | Blank page cell: an inspection dropped without a word | 3 |
| Dec 23 | "Pop Pop’s- 6600 MENAUL": no blank before the dash; the week refused | 3 |
| Dec 23 | STRIPES BURRITO CO printed without its column header; caught before it was published | 2 |

- **Layer 1, extraction** (the library gave text that didn't belong): 3, all page footers.
- **Layer 2, structure** (right text, wrong row or paragraph): 3.
- **Layer 3, interpretation** (right text, right place, and our own pattern couldn't make sense of it): **7 of 13**.

**How many would a better library have prevented? None, by swapping it.** Every plain text library tested returns the
footer as ordinary text. The three footer failures are cured by reading the tags, which mark a footer as decoration;
we have done that since December 5. The other ten were ours. This week's was layer 3, as suspected.

**The error message hid a worse problem.** Fixing only the dash would have made the week read, and filed STRIPES
BURRITO CO's inspection (2505 Wyoming) under STRIPES BURRITO LLC (5211 Gibson), the place above. The obvious one-line
fix, "split at the first dash before a digit", also gets 21 of the city's 3,950 places wrong.

Two more failures were found by tests, not by the public: pdfplumber's page-by-page tag reader crashes on files
re-saved by other tools (a real library bug, avoided), and a wiped page tree makes pdfminer return pages in scrambled
order.

## Results

Wrong is worst: it publishes something false. Missing is next. "Crashed" is fine for a broken file.

### Our weekly reports

15 reports, 695 inspections, 5 fields each: 3,475 fields. Letters and digits must match. One neutral reader turned
every tool's output into rows, so only the tool differs. Speed is one 41-page report on a busy M3 Max.

| Tool | Right | Wrong | Missing | Rows under the wrong place | Closures lost or wrong | Seconds |
|---|---|---|---|---|---|---|
| **Tags**: PDFium | 3475 | 0 | 0 | 0 | 0 | 1.2 |
| **Tags**: pdfplumber (ours) | 3475 | 0 | 0 | 0 | 0 | 25 |
| **Tags**: PDFBox | 3475 | 0 | 0 | 0 | 0 | 7.3 |
| **Tags**: poppler `pdfinfo -struct-text` | 3475 | 0 | 0 | 0 | 0 | 13 |
| Tags: OpenDataLoader | 3471 | 2 | 2 | 2 | 0 | 7.4 |
| Text: poppler `-layout`, `-bbox-layout`, `-tsv` | 3473 | 2 | 0 | 1 | 0 | 0.2-0.3 |
| Text: PDFium | 3473 | 2 | 0 | 1 | 0 | 0.5 |
| Text: pdf.js | 3473 | 2 | 0 | 1 | 0 | 0.7 |
| Text: PyMuPDF | 3473 | 2 | 0 | 1 | 0 | 0.9 |
| Text: pdfplumber | 3473 | 2 | 0 | 1 | 0 | 5.0 |
| Text: PDFBox | 3473 | 2 | 0 | 1 | 0 | 7.8 |
| Text: pypdf layout / plain | 3460 / 3467 | 7 / 3 | 8 / 5 | 1 / 3 | 0 | 3.4 / 2.2 |
| Text: Tika | 3463 | 12 | 0 | 12 | 1 | 15 |
| Text: poppler `pdftohtml -xml` | 3169 | 1 | 305 | 0 | 9 | 0.2 |
| Text: pdfminer.six lines | 3149 | 1 | 325 | 0 | 9 | 3.1 |
| Tables: Camelot lattice | 3469 | 6 | 0 | 5 | 1 | 32 |
| Tables: pdfplumber | 3468 | 3 | 4 | 0 | 1 | 9.4 |
| Tables: Camelot hybrid | 3466 | 3 | 6 | 0 | 0 | 28 |
| New: OpenDataLoader without tags | 3464 | 1 | 10 | 0 | 1 | 32 |
| Tables: Camelot stream | 3317 | 4 | 154 | 2 | 3 | 5.1 |
| Tables: Tabula lattice | 3150 | 14 | 311 | 2 | 4 | 6.7 |
| Tables: PyMuPDF `find_tables` | 3127 | 4 | 344 | 1 | 10 | 19 |
| New: LiteParse | 2469 | 94 | 912 | 84 | 18 | 2.7 |
| New: pdf-inspector | 809 | 265 | 2401 | 196 | 58 | 0.8 |
| New: PyMuPDF4LLM | 669 | 47 | 2759 | 14 | 43 | 37 |
| Tables: Tabula stream, img2table, Camelot network | 635, 160, 0 | 0 | the rest | 0 | 51-59 | 4-8 |

Read these with care:

- **The expected answers were first made by our own tag reader.** Three other tag readers agree on every field, and
  the December 13-19 report was counted by eye (51 inspections, 2 closures). But a mistake all four share would not
  show.
- The text tools' two "wrong" fields are really one. The Dion's row, with the footer above it, is wrong. The other is
  a page number, "6", that is printed but carries no tag: there the text tools are right and ours misses it.
- So on our reports, plain text by position is nearly as good as tags. The gap opens when text wraps or a footer lands
  mid-table.

Slower tools ran on the two hardest reports only (74 inspections, 370 fields):

| Tool | Right | Wrong | Missing | Seconds for 6 pages |
|---|---|---|---|---|
| Tags: pdfplumber (ours) | 370 | 0 | 0 | 3 |
| OCRmyPDF (Tesseract) | 346 | 15 | 9 | 8 |
| **MinerU** | 343 | 2 | 25 | 32 |
| RapidOCR | 338 | 2 | 30 | 37 |
| Tesseract | 301 | 16 | 53 | 12 |
| Apple Vision | 176 | 7 | 187 | 21 |
| PaddleOCR PP-StructureV3 | 124 | 70 | 176 | 318 |
| Docling | 65 | 0 | 305 | 70 |
| Marker | 19 | 0 | 351 | 14 |
| Unstructured `hi_res` (read all 63 pages) | 7 | 2 | 361 | 724 |

Docling and Marker read every letter correctly. They merge the city's tightly packed columns, so the date, number and
type come out as one cell. Someone who knows this table could split them again, which is the kind of patching we are
trying to stop.

### The next surprise

Small tables printed by Chrome, holding real rows and one surprise each. They were fixed before any reader ran on
them. This is **our own table reader**, before and after this work (the detail-page check can't help here: there are
none).
"Before" is a blind test. "Now" is not: the reader was improved after seeing "Before". The tools further down were
not adjusted to these cases.

| Surprise | Before | Now |
|---|---|---|
| None: a plain table | 7 right | 7 right |
| Blanks missing around the dash | week refused | 6 right, 1 set aside |
| Long and short dashes | week refused | 6 right, 1 set aside |
| Curly quotes, accents | 7 right | 7 right |
| Brackets and symbols in names | 7 right | 7 right |
| Numbers and hyphens in names | 7 right | 6 right, 1 set aside |
| Blank page cell, left out of the tags | 7 right | 0 right, 7 set aside |
| Blank type cell, left out of the tags | 0 right, **7 WRONG** | 0 right, 7 set aside |
| Cells that wrap | week refused | 7 right |
| Place names that wrap | week refused | 7 right |
| A new column | 7 right | 7 right |
| Columns in a new order | 7 right | 7 right |
| Page footer between place and rows | 7 right | 7 right |
| Column header missing for two places | 5 right, **2 WRONG** | 7 right |
| No borders | 7 right | 7 right |
| Address on a row of its own | week refused | 0 right, 7 set aside |
| No tags | week refused | week refused |
| A scan | week refused | week refused |

What that shows:

- **An empty cell can be left out of the tags altogether.** Chrome does it. Every later value shifts left, so the
  closure became the inspection type and the page number became the status. Counting cells against the header catches
  it.
- The same guard sets aside a row whose *last* cell is missing, which the old reader happened to read right. That is
  the price: a missing cell can't be told from a shifted one.
- Tags failed on the blank cell, where plain text was right. Plain text failed on wrapped cells and footers, where
  tags were right. No tool alone survives them all.

The tools themselves, through the neutral reader, out of 18:

| Tool | Right | Wrong | Fails on |
|---|---|---|---|
| OpenDataLoader without tags; Tabula lattice | 15 | 1 | no borders, scans, address on its own row |
| OpenDataLoader with tags | 15 | 2 | blank cell, address on its own row, scans |
| Tags: PDFium, pdfplumber, PDFBox, poppler | 14 | 2 | blank cell, address on its own row, no tags, scans |
| pdfplumber tables, Camelot lattice | 14 | 1 | no borders, scans, address on its own row |
| RapidOCR | 14 | 4 | wrapped cells, footer in the table; **reads the scan** |
| Docling | 14 | 4 | wrapped place names, footer in the table, address on its own row |
| Marker (ten cases) | 8 of 10 | 2 | wrapped place names, address on its own row; **reads the scan** |
| MinerU (ten cases) | 5 of 10 | 4 | wrapped place names, no borders, address on its own row, scan (one character) |
| Text by position (ten tools) | 13 | 4 | wrapped cells, footer in the table, scans |
| Text without positions (PDFBox, Tika, pypdf plain) | 11 | 6-7 | also a new or moved column |
| LiteParse | 5 | 11 | long tables |
| Tesseract, Apple Vision, OCRmyPDF | 0-1 | 14-18 | one or more characters in nearly every table |
| Unstructured (ten cases), PaddleOCR (two), PyMuPDF4LLM, pdf-inspector, Tabula stream, Camelot network | 0 | 2-17 | even the plain table |

### Damaged files

17 broken copies of one report (first four pages read). No library can tell you a page is missing, doubled or out of
order: all of them read what is there. Our own footer check does that, and still skips and names every one.

- Cut short, empty, a web page, or locked: nearly all raise an error, as they should. PyMuPDF returns nothing, without
  an error, for the cut-short file and the web page. So "no rows" must count as a failure.
- Tags stripped: the tag readers return nothing. Text tools and ruled-table finders still read it.
- 20 KB wiped from the middle: PDFium, pdf.js, pypdf and Tabula refuse it. Poppler, pdfminer, PyMuPDF and PDFBox
  repair it and carry on, which is how pages came back scrambled.
- A page doubled: text tools and PDFium's tags read its rows twice. The whole-document tag readers don't.

### The detail pages and the older layouts

- **Detail pages** (303 violations of one report, word for word): text by position gets 264 right; the other 39 each
  have a page footer inside. OpenDataLoader gets 294-296. Ours drops the footers by their tag. Table finders are no
  use on prose.
- **The older layouts** (171 inspections, four reports): every text-by-position tool reads all of them, except one row
  by pypdf. Text in drawing order (pypdf plain, Tika, unsorted PDFBox) reads none of the 2021-2024 ones.

### Other agencies' PDFs

Facts a person reads on the first page, found with the right neighbours. None of these files is tagged. **Tags are a
gift from Word, not something to count on elsewhere.**

| Kind of PDF | Text by position | pdfplumber tables | OpenDataLoader | MinerU | Marker | Docling | RapidOCR |
|---|---|---|---|---|---|---|---|
| Form, typed in a ruled grid (Omaha) | 10/10 | 9/10 | 10/10 | 9/10 | 9/10 | 10/10 | 10/10 |
| Form, answers drawn as circles (South Carolina) | 9/9 | 0/9 | 9/9 | 9/9 | 9/9 | 8/9 | 9/9 |
| Ruled table, wrapped cells (Porter County, IN) | 3/7 | **7/7** | **7/7** | **7/7** | 3/7 | 4/7 | 3/7 |
| Table without vertical lines (Vanderburgh County, IN) | 1/5 | **5/5** | **5/5** | **5/5** | **5/5** | **5/5** | 1/5 |
| Blocks by position, no table (Bell County, TX) | **8/8** | 0/8 | 5/8 | 7/8 | **8/8** | 3/8 | **8/8** |
| Scan filled in by hand (Connecticut, two) | 0/16 | 0/16 | 0/16 | 5/16 | 3/16 | 3/16 | **11/16** |

- **South Carolina's answers aren't text**, and the scores above don't count them. IN and OUT are filled circles. No
  text tool shows them, and none warns you. pdfplumber's `curves` gives every circle with its position and fill: all 8
  answers on the page came out right.
- A fillable form (Bell County's septic application) keeps its answers in form fields. pypdf's `get_fields()` lists
  all 91 by name. The form is blank, so there were no answers to score.
- 11 of 16 on handwriting is good for a free tool and not good enough to publish unchecked.

## Techniques, beyond the library

**Splitting "NAME - ADDRESS".** The city's status feed keeps names and addresses apart, so the right split is known
for 3,950 places. Each was printed with different dashes. Right / wrong / refused:

| Way | `NAME - 1 ST` | `NAME- 1 ST` | `NAME – 1 ST` | `NAME-1 ST` | `NAME, 1 ST` |
|---|---|---|---|---|---|
| The old pattern | 3947 / 1 / 2 | 0 / 1 / 3949 | 0 / 1 / 3949 | 0 / 1 / 3949 | 0 / 1 / 3949 |
| First dash before a digit | 3927 / **21** / 2 | 3927 / **21** / 2 | 3927 / **21** / 2 | 3927 / **21** / 2 | 0 / **63** / 3887 |
| usaddress | 3870 / **36** / 44 | 3870 / **36** / 44 | 3870 / **36** / 44 | 14 / **3396** / 540 | 3887 / **15** / 48 |
| libpostal | 3719 / **93** / 138 | 3719 / **93** / 138 | 3719 / **93** / 138 | 7 / **1237** / 2706 | 3719 / **93** / 138 |
| **Ours now** | 3946 / 0 / 4 | 3946 / 0 / 4 | 3946 / 0 / 4 | 0 / 2 / 3948 | 0 / 2 / 3948 |

Address parsers always give an answer. That is the trouble with them here.

**Letting the document check itself: the best idea of the lot.** Across the archive, 97% of the 695 rows match their
own detail page letter for letter. The rest differ in small ways ("CO" and "LLC", a unit left out) and still agree on
the street. A handful have no matching block, because the city left it out or mistyped the date. It raised no false
alarm in 15 reports and catches both this week's hidden misfiling and any row that slides under the wrong place. It
can't say where a name ends, since both pages are typed by hand, so the dash rule still does that. The two pages do
contradict each other once: on Nov 8-14, 2026, RT-FOODEST-107666-2026 is "Approved" in the table and "Conditional
Approved" on its own page. We show the table's.

**Known places.** Only 50 of 488 places had been printed the same way in an earlier report of ours. The status feed
knows 72% of a week's inspections by number. Useful as a hint, too thin to rely on.

**Two readers that must agree.** Tags checked by plain text: 2 disagreements in 695 rows, both real oddities. Cheap
and quiet, but they share blind spots, and the detail-page check does the same job better. Checked by OCR it is
useless: Tesseract disagreed on 56 of 74 rows, Apple Vision on nearly all, RapidOCR on 14, and our reading was right
each time.

**Tables with no lines.** Corrected on December 23, 2026: this page first recommended OpenDataLoader for these. It
finds no table at all without ruling lines, on three pages tried. (The Vanderburgh County table it read does have some.)

What worked is our own code, about 230 lines: find the strips of page that nearly every row leaves empty, and call
those the column edges. A value that runs over a strip stays whole. A line joins the row above only if it sits closer
than usual and under filled cells. A table over several pages gets one set of edges, from all its rows. On our 15 tagged
reports, with the tags ignored, it got 692 of 695 inspections letter for letter. It was tuned on those, so expect less
elsewhere. On an 18-page audit schedule, the 115 rows checked add up to the printed totals. It can't read cells that
wrap and are centred up and down.

**Failing smaller.** This mattered more than the library. One missing space hid 51 inspections and 2 closures. Now it
would cost one place, named on the page. A whole report is still refused when more than a quarter is in doubt, because
then it is a new layout.

**Local language model.** Gemma 4 26B, on this Mac, fixed output schema, every value checked to be printed in the PDF.
It took 68 seconds for two pages. From the page's text it read 109 of 115 fields, got one place wrong and lost one
inspection. From a picture of the page it got 12 of 115: it misread most inspection numbers, and the check dropped
those rows. It was the only reader to understand an address on a row of its own. The check has a hole worth
remembering: it proves each value is real, not that they belong together. The model filed the Dion's inspection under
another heading, and every value passed.

## Which tool for which PDF

Look first: `pdfinfo file.pdf` says whether it is tagged, has a form, and what made it. `pdftotext -layout file.pdf -`
shows whether there is text at all.

| Your PDF | Use | Not |
|---|---|---|
| Tagged ("Tagged: yes"; Word, recent Chrome) | Its tags: pdfplumber's `structure_tree`, or PDFium if speed matters. Count each row's cells against the header | Anything that guesses |
| Untagged table with ruling lines | pdfplumber `extract_tables`; OpenDataLoader for a second opinion | Camelot network, Tabula stream |
| Untagged table with ruling lines and wrapped cells | pdfplumber `extract_tables`, or OpenDataLoader | Text by position: wrapped cells interleave |
| Untagged table, no lines at all | Columns worked out from the strips that stay empty from row to row ([how](#techniques-beyond-the-library)), then look at the page | OpenDataLoader: it found none on three pages. MinerU failed the one it was given |
| Blocks or labels at fixed positions | Words with positions: pdfplumber, or PyMuPDF if AGPL is fine | Table finders |
| Prose | Text by position (poppler, pdfplumber, PDFium) | Table finders; text in drawing order |
| Fillable form | The form fields: pypdf `get_fields()` | Text extraction |
| Form with drawn ticks or circles | pdfplumber `curves` and `rects`, matched to the column titles | Text extraction: it drops them silently |
| Scan, typed | RapidOCR | Tesseract, if every character matters |
| Scan, handwritten | RapidOCR for a first pass, then a person or a paid service | Publishing it unchecked |

Whatever you use: count what you read against something the document itself says, treat "no rows" as a failure, and
decide beforehand what happens to one bad row.

## Licence, weight and upkeep

Versions are the ones tested. Facts read from each project's own pages on December 23, 2026.

| Tool | Licence | Install | Upkeep |
|---|---|---|---|
| pdfplumber 0.11.11, pdfminer.six | MIT | about 10 MB | Maintained; pdfminer.six slowly |
| pypdf 7.4.2 | BSD | 2 MB | Very active |
| pypdfium2 5.16 (PDFium) | Apache/BSD | small, one binary | Very active |
| PyMuPDF 2.3 | **AGPL or paid**: a public service built on it must publish its source | 100 MB | Active |
| poppler 26.11 | **GPL**; running it as a separate program is fine | system package | Monthly releases |
| pdf.js 6.5 | Apache | Node | Active |
| PDFBox 3.0.8, Tika 3.4 | Apache | Java, 13 and 62 MB | Active |
| Camelot 2.3 | MIT | OpenCV, pandas | Active |
| Tabula (Java) 1.0.5 | MIT | Java | **No release since 2021** |
| OpenDataLoader 2.7 | Apache | Java, 24 MB | Active |
| Docling 2.159 | MIT; models open | 1.0 GB and models | Very active |
| Marker 2.2.1 | Code Apache; **models barred above $5M revenue or funding** without a licence | 0.4 GB and models | Active |
| MinerU 4.4.6 | Own licence, Apache-based; **online services must credit it** | 1.2 GB and models | Active. Its server mode sends usage counts and `--remote` uploads files; the `mineru-kit` command used here does neither |
| Unstructured 0.27 | Apache | 1.4 GB and models | Very active |
| RapidOCR 3.10 | Apache | 230 MB with models | Active |
| PaddleOCR 3.8 | Apache | 1 GB and 1.7 GB of models | Active |
| Tesseract 5.5, OCRmyPDF 17 | Apache; MPL | system package | Active |
| usaddress; libpostal | MIT | small; **1.8 GB of data** | Both quiet |

Everything here can run in GitHub Actions except Apple's Vision, which needs a Mac. The layout models would add
gigabytes to download on each run, or a cache to look after. This was judged from their install sizes, not run there.

Older write-ups say Marker is GPL and MinerU is AGPL. Both changed in 2026.

## Paid services

Not tried: that needs accounts, money and uploads, which are David's to decide. Prices and claims are from each
vendor's own pages on December 23, 2026. "Our year" is one 41-page report a week. "Forms" is 10,000 two-page forms,
once.

| Service | Per 1,000 pages | Our year | Forms | Worth knowing |
|---|---|---|---|---|
| [AWS Textract](https://aws.amazon.com/textract/pricing/) | Tables $15; forms $50 | $32 | $1,000 | Your files may be used to improve it unless you opt out |
| [Azure Document Intelligence](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/prebuilt/layout) | Layout $10 | $21 | $200 | Doesn't join a table across pages; keeps files 24 hours |
| [Google Document AI](https://cloud.google.com/document-ai/pricing) | Layout $10; forms $30 | $21 | $200-600 | Warns that tables over a page break may split |
| [Adobe PDF Extract](https://developer.adobe.com/document-services/pricing/main/) | Not public | $0 (500 free a month) | Ask them | Doesn't take fillable forms |
| [Mistral OCR 4.1](https://docs.mistral.ai/models/ocr-4-1) | $4 | $9 | $80 | Its pages disagree on whether it trains on your data |
| [Claude, PDF input](https://platform.claude.com/docs/en/build-with-claude/pdf-support) (Sonnet 5.6) | about $6-39 by tokens | $13-83 | $123-783 | Gives any shape you ask for; no confidence score |

- None says it uses a PDF's tags. None publishes an accuracy figure that can be compared with another's.
- For our tagged weekly report they offer nothing: free tools already read every field.
- **They are worth a trial for one thing: handwritten scans.** Ten pages of the Connecticut forms would settle it.

## Not tested

- Nothing ran inside GitHub Actions. Windows and Linux weren't tried.
- No language other than English, no right-to-left text, no maths, no PDF over 44 pages.
- The other agencies' files are one or two each, first page only, with 5 to 10 facts. They show kinds of trouble, not
  rates.
- Slow tools ran on two reports and, for some, ten surprises. PaddleOCR took over a minute a page, so it got two,
  and of the other agencies' files only the two handwritten scans (3 of 16 facts).
  Tools ran on default settings; a specialist could do better with most.
- pikepdf/qpdf was looked at, not scored: it reaches the tag tree but doesn't turn a page's codes into text, so it
  can't read a table alone. pdfminer.six is the same: pdfplumber's tag reader is built on it.
- Camelot's new `ml` mode, OpenDataLoader's hybrid mode (it runs Docling), GLM-OCR and other new vision models weren't
  tried.
- Bigger language models weren't tried. The graphics chip was shared with other work that day.
- Speeds were taken on a busy machine. Trust the order, not the digits.

Independent tests agree on the main point. [Soric and others](https://arxiv.org/abs/2511.16134v2) found simple
rule-based tools do best on ruled tables made in Word, and model-based ones on the rest.

## Run it again

Each tool lives in its own environment outside the project. The project itself needs only pdfplumber.

```bash
W=~/pdf-bakeoff
uv venv --python 3.12 $W/light && VIRTUAL_ENV=$W/light uv pip install pdfplumber pypdf PyMuPDF pymupdf4llm pypdfium2 'camelot-py[base]' usaddress ocrmypdf ocrmac
PYTHONPATH=. uv run python scripts/pdf_bakeoff/cases.py $W/cases "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
$W/light/bin/python scripts/pdf_bakeoff/adapters.py pymupdf $W/results/weekly --pages 8 data/archive/2026-*.pdf
$W/light/bin/python scripts/pdf_bakeoff/adapters.py pymupdf $W/results/surprises $W/cases/surprises/*.pdf
PYTHONPATH=. uv run python scripts/pdf_bakeoff/score.py $W/results $W/cases
```

- `adapters.py` holds every tool. Result folders are `weekly`, `surprises`, `damaged`, `others`, `details`
  (`2026-10-25…pdf`) and `legacy` (the 2021, 2024 and January 2025 reports; also needs the `pdfplumber` tool's
  results).
- Java and Node tools need `PDFBOX_JAR`, `TIKA_JAR`, `TABULA_JAR` or `PDFJS_DIR` set. PaddleOCR 3.8 needs
  `tokenizers<1`. Docling needs `ocrmac` on a Mac, or it fails on scans.
- Other agencies' PDFs aren't committed, since they name people. `other_agencies.json` has their addresses and the
  expected facts. Save each under its name there. Check `robots.txt`, and fetch one at a time.
- `readers.py` compares our reader before and after; `splits.py` the ways to split a name; `agreement.py` the second
  readers; `local_model.py` a model in Ollama.
