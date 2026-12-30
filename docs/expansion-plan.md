# Expansion plan: from one city to the top 200 metros

Written 2026-12-21, hosting revised 2026-12-22. A recommendation, not yet approved. Built so far: the protections in
[DESIGN.md](DESIGN.md#only-code-that-passed-goes-live), and a local database of 43 agencies
([what it showed](#what-the-local-build-showed)). Nothing from it is published.

**The steps, in order, and where each stands: [plan.md](plan.md).** Its order is newer than the waves below. Every
state, what to go after and how: [attack-plan.md](attack-plan.md).

Two lists go with it: [every top-200 metro](coverage-200-metros.csv) with its status and planned order, and
[every source found](inspection-sources.csv) with what was checked.

## In short

- **Plan by inspecting agency, track by city.** One agency often covers many cities. Four sources (South Carolina,
  Florida, Georgia, Louisiana) cover at least half the people in 32 of the 200 metros.
- **#1 is South Carolina, #2 is Florida.** Both publish current results statewide, in the inspector's words, with a page
  or PDF per inspection and closures marked. They meet today's source rule without changing it.
- **About 60 readable sources reach 118 million people, 44%** of everyone in the top 200 metros (267 million).
- **The next big step is permission, not code.** One vendor, MyHealthDepartment, holds sources for about 34 million more
  people and tells all bots to stay out.
- **Hosting: one Postgres database and one small web app, both on Render, with report files on Cloudflare R2.**
  Albuquerque stays where it is until the new version matches it page for page.

## The order

"Metros" counts those where the sources so far cover at least half the people. Totals include Albuquerque, which is
live. People are 2025 Census estimates.

| Wave | Agencies | People added | Running total | Metros | Why here |
|---|---|---|---|---|---|
| 1 | South Carolina | 4.5M | 2% | 7 | Smallest complete case: 23,764 places, 52,104 inspections in 12 months, one PDF each |
| 2 | Florida | 21.7M | 10% | 23 | Most people of any one source. Weekly file of closures with close and reopen times |
| 3 | Georgia, Louisiana | 9.7M | 14% | 33 | Same vendor software: one reader, two states |
| 4 | 25 open datasets: New York City, New York State, Los Angeles County, Chicago, Seattle, Las Vegas, San Jose, Sacramento and others | 44.5M | 30% | 48 | Easy to read, but most have no document per inspection (decision 2) |
| 5 | Two shared lookups: North Carolina, Kentucky, Salt Lake and part of Illinois on one; Pennsylvania, Arkansas, the Dakotas, Vermont, Wyoming and Alaska on the other; and Detroit's suburbs | 20.8M | 38% | 68 | Three readers, many agencies |
| 6 | 18 separate lookups: Mississippi, Alabama, Oklahoma, Philadelphia, Harris County, DC and others | 16.7M | 44% | 84 | One reader each |
| 7 | Ask first: MyHealthDepartment agencies and sites that refuse scripts | up to 55M | | | Needs a yes from the agency or vendor |
| 8 | Test, then place: about 85 lookups found but not read, among them Phoenix, San Diego, Dallas, Denver | up to 48M | | | Some will move into wave 6 |
| 9 | Records requests, and places where nothing was found | 45M | | | Mostly suburbs of big metros, New Jersey, Massachusetts, Connecticut |

**Check first in South Carolina:** its table marks only 21 suspensions, all since March 2025. Compare those
with its reports before saying anything about how often places are closed.

**Chicago is no longer the pick for second.** Its data is the easiest to read, but it has no result that means "ordered
closed" and no page per inspection. It moves to wave 4.

**Big metros that stay mostly uncovered after wave 6:** Dallas, Houston city, Phoenix, Boston, Riverside, San Diego,
Denver, Baltimore, San Antonio, Portland, Minneapolis outside the city. Most are in waves 7 and 8.

**Rio Rancho** stays on its own track: it starts when the state answers a records request
([status-flows.md](status-flows.md#what-rio-rancho-would-take)).

## Tracking 200 cities

A city's status comes from its agencies, so nobody updates 200 rows by hand.

| City status | Meaning |
|---|---|
| Not started | No agency covering it is being worked on |
| In flux | Some of its people are covered, or an agency is being built, previewed or stalled |
| Complete | Live agencies cover at least 90% of its people |

| Agency step | What must be true to reach it |
|---|---|
| Found | We know who inspects and where results are |
| Checked | The source answered, its rules allow reading, and a sample is saved |
| Preview | Every result word has a reviewed meaning; the pages exist, hidden from search engines |
| Live | A person compared a sample of pages with the source, including every closure in it |
| Stalled | The source stopped, changed or refused. Pages stay up and say when the last inspection was |

A daily check moves a live agency to Stalled when its newest inspection is older than normal for that agency. This is
not optional: sources die quietly. Dallas, Pittsburgh, and Prince George's County all stopped or fell months behind, and
Iowa changed systems in October 2026.

## Hosting

The static site can't grow into this. It writes one file per place, and GitHub Pages caps a site at 1 GB, which is about
100,000 places. Florida alone has 68,360 licences. The data is small: all of Chicago since 2010 is about 0.4 GB.

**Recommended**

1. **Collect** daily in GitHub Actions, one job per agency, as now. Save the original first, then read it.
2. **Store** in one Postgres database on Render: agencies, places, inspections, violations, and which original each
   came from. Every row carries its agency. An agency's day loads completely or not at all, so a bad day leaves
   yesterday's data up and touches no other agency.
3. **Serve** with one small Python app that draws a page when someone opens it, reusing today's page code, behind a
   cache.
4. **Keep** original documents on Cloudflare R2, which charges for storage but not for people opening the files.

**What GitHub holds, and what it never will** (measured 2026-12-23)

| What | Where | Size |
|---|---|---|
| Code, docs, tests, a few sample rows per agency | GitHub | 4 MB |
| Albuquerque's reports and status feed | GitHub, as now | 31 MB, growing about 145 MB a year |
| Other agencies' downloads (`data/agencies/`) | This Mac, copied to R2 with `nm-health agencies backup` ([backups.md](backups.md)) | 245 MB for 12 months of 44 agencies |
| The database (`data/inspections.db`) | Never stored in Git: rebuilt from the downloads. Postgres when hosted | 508 MB |

- GitHub blocks any file over 100 MB and asks for repositories under 1 GB. The database alone breaks the first limit, and
  a daily copy of every agency's download would break the second within a week. `.gitignore` keeps both out.
- A GitHub Actions job stops after 6 hours. A first fetch of a slow source (Pennsylvania, the Illinois counties) takes
  longer, so it runs on this Mac and its download is uploaded to R2. The daily job then asks only for what is new.
- Each download is stored as one file per agency, not thousands of small ones.

Sources: [GitHub file and repository limits](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github),
[Actions limits](https://docs.github.com/en/actions/reference/limits), [R2 prices](https://developers.cloudflare.com/r2/pricing/).

**Cost** (prices read 2026-12-21). Database from $6 a month plus $0.30 per GB; web app about $7 a month. R2 is free for
the first 10 GB, then $0.0185 per GB a month from January 1, 2027, so 1 TB is about $18. Database rows for waves 1 to 6 should add roughly 2 to 3 GB
a year. Reports are far bigger: South Carolina's PDFs carry photos and the few opened ran from 59 KB to 1.6 MB each.

**Rehearsed on this Mac, 2026-12-29,** with a throwaway Postgres 17 given 1 GB of memory:

- The app drew 302 pages (every state and agency, searches, towns, places) from Postgres and from SQLite, and all came
  out identical once ties were given a fixed order.
- The whole database is 1.2 GB there: 588,000 places, 1 million inspections, 1.6 million violations. The typical place
  opens in 7 ms and a search over the country in 50 ms. The slowest page, an agency's, took a third of a second.
- The project's own load code works against it. Florida, the biggest agency, reloads in 20 seconds and needs 1.3 GB of
  memory, so loads belong in the daily job, not in the web app.
- What moving still needs: a small adapter, since the code talks to SQLite (its `?` marks and its connection).

**Not chosen**

- *Supabase.* The first pick here until report files were sized. It bundles sign-in and other features this site doesn't
  need, and terabytes of files cost less on R2.
- *SQLite.* The closest second: cheaper, and one file per agency isolates failures well. But the daily jobs would have
  to ship files to a server we run. Fine to switch to if the bill ever matters.
- *Firebase.* Built for app documents, weak at the counting, sorting and joining these pages do.
- *One repository and static site per agency.* No database at all, but 200 of everything to look after and no search
  across cities.

**Albuquerque's risk:** none until we choose. Its site, address and daily job stay as they are. It is also loaded into
the database, and the new app must produce the same pages before anything moves.

## What the local build showed

On 2026-12-23, 43 agencies were loaded into one SQLite file on David's computer ([agencies.md](agencies.md)): 540,076
inspections of 347,135 places in 12 months, from agencies covering about 92 million people in the top 200 metros.

- **The size is easy.** The database is 0.4 GB. Pages took 3 to 330 ms, Florida included.
- **Most open data was as easy as hoped:** about 60 to 110 lines per agency, most of it naming columns.
- **The slow part is meaning, not code.** Many agencies don't say what a result word means or whether a place may stay
  open.
- **Data goes stale quietly.** Five of the 41 stop between July and September 2026.
- **Alameda County, California has open data after all.** The first survey had it as records requests only.
- **Mississippi is easier than planned.** Its lookup lists a whole week for the whole state in one page, so it can move
  from wave 6 to wave 4.
- **Georgia and Louisiana are harder than planned.** Their portal gives five places at a time, about 45,000 requests for
  Georgia. Ask the states for a file before building wave 3.

## Rules for every agency

- **Obey the site's bot rules.** If `robots.txt` says no, or a page needs a CAPTCHA, we ask or file a records request.
  We don't work around it.
- **Never guess a closure.** Each agency gets its own status table; an unknown word stops that report, not the site.
  Where an agency doesn't mark closures, the page says so.
- **Drop private details on arrival.** Harris County's data includes owners' phone numbers and emails, and Santa
  Clara's notes can name staff.
- **Only code that passed goes live,** and an agency's change must not alter another agency's pages.

## Decisions for David

1. **Hosting:** Render and R2, as above?
2. **Source rule, needed before wave 4:** open datasets have no document per inspection. Recommended: accept data the
   agency itself publishes, link to its lookup or the exact record, and keep our saved copy. Today's rule wants a
   source meant for people.
3. **Bots, needed before wave 7:** who asks MyHealthDepartment and the agencies, and in whose name.
4. **What makes this different.** Others already cover much of the country: DineScores says 750,000 kitchens in 46
   states, and an app called Shiny Fork says 900,000 (their own claims, not checked). They score and summarise. This
   site keeps the original record, quotes the inspector and tracks how long a place was closed. Worth protecting as we
   grow.

## How sure this is

- Seven research passes on 2026-12-21 found 228 sources, and two checking passes tried to disprove 77 of them. Of the 59
  sources in waves 1 to 6, 16 were read once but not checked again; the `second_check` column says which.
- Coverage is counted by county. Where a city runs its own program and wasn't found, its people are counted under the
  county, so some totals run high.
- North Carolina, Kentucky and Georgia are counted statewide, but only some of their counties were opened.
- Only `robots.txt` was checked for most sources. Terms of use still need reading, agency by agency, at "Checked".
- This research sent MyHealthDepartment a few dozen small requests, some after its bot rules had been read, which it
  should not have. None of that data is used, and the plan treats it as off limits until someone says yes.
- Boston's and Wake County's own data servers also say no to bots. Boston is in wave 7; Raleigh is covered by the North
  Carolina lookup instead.
