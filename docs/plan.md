# The plan, on one page

Every step from "one city" to "the whole country", and where each stands. Updated 2026-12-25.
When a step changes, change it here and nowhere else.

**Where we are:** 89 agencies in 39 states and Washington, DC, are loaded on David's Mac: 857,928 inspections of
537,242 places in the last 12 months. Only Albuquerque is on the public site.

**Downloads are running** again since 2026-12-25, 10:51 am. If they stop: [resume.md](resume.md).

| Part | What it does | Steps | Now |
|---|---|---|---|
| **1. Collect** | Get each place's inspections into one database | 1 to 10 | All but steps 4, 6 and 8 are done. Steps 4 and 6 are downloading |
| **2. Publish** | Turn that database into the public site | 11 to 17 | Step 13 is done. The rest needs David's choices |
| **3. Ask** | Get permission where a site keeps bots out | Alongside | Letters written, nothing sent. Needs David's yes |

## Part 1: Collect

One reader often serves many places, so each step is one kind of website. "People" counts the top 200 metros only.

| Step | What | People | Now |
|---|---|---|---|
| 1 | Rhode Island, Omaha, Tucson, southwest Idaho, Detroit's suburbs | 6.1M | **Done** 2026-12-22 |
| 2 | North Carolina, Kentucky, Salt Lake County, seven Illinois counties, Delaware County PA | 11.5M | **Done** 2026-12-24 |
| 3 | Pennsylvania, Arkansas, North Dakota, South Dakota, Vermont, Wyoming | 6.8M | **Done** 2026-12-23 |
| 4 | Philadelphia, DC, Tulsa, Camden, Montgomery County PA, Fargo | 4.6M | **Downloading,** one after another. Only Philadelphia is left. Loaded: DC, Montgomery County, Tulsa, Camden and Fargo. Bucks County PA is out: nothing on its site since March 2026 |
| 5 | Alabama | 2.1M | **Done** 2026-12-23 |
| 6 | Phoenix | 4.7M | **Downloading**, about a day and a half |
| 7 | Kansas City, Clay County MO, Ogden, Montana, eastern Idaho | 1.1M | **Done** 2026-12-25 |
| 8 | Iowa | 1.3M | Waiting for David: do its terms allow this? |
| 9 | Monmouth County NJ, Farmington Valley CT, Dayton, Youngstown and Greene County OH, Madison, Evansville | 2.3M | **Done** 2026-12-25. Nebraska and Porter County IN moved to the asks: their terms forbid it |
| 10 | Everything marked Test in the [state list](attack-plan.md#state-by-state) | | **Checked,** all but Iowa. San Diego, Everett, Baltimore's closures, Oklahoma outside Tulsa, Fresno, Long Beach's closures, Sonoma, San Bernardino, Ventura and Brazos (Texas) are loaded. Dallas, Indianapolis and Naugatuck Valley are out. Harris County waits for David, and so do sites on Accela ([why](attack-plan.md#the-methods)) |

**Each step goes the same way:** read the site's rules, save a sample, write down what each result word means, build the
reader with tests, download 12 months, load it, compare with the source, back it up to R2, update this page.

## Part 2: Publish

The live Albuquerque site stays where it is until step 14 matches it page for page.

| Step | What | Now |
|---|---|---|
| 11 | Put this work on GitHub and merge it | Waiting for David's OK. It is only on this Mac so far |
| 12 | Choose the hosting (recommended: Render for the database and site, R2 for files), and whether data with no page per inspection may be published | Waiting for David |
| 13 | Make the site's code work for any agency, with no change to Albuquerque's pages | **Done** 2026-12-25. Every agency's places show a year strip and their closures, by the live site's own rules. Albuquerque's 1,418 files came out identical ([how](DESIGN.md#one-set-of-rules-for-every-agency)). To see them: `nm-health agencies serve` |
| 14 | Host the database and site with Albuquerque only, and compare with the live site | Not started |
| 15 | Add South Carolina, then Florida, which tests the size. Say plainly what we don't have ([no-results.md](no-results.md)) | Not started |
| 16 | Add the other agencies in groups. A person compares some pages of each with the source, and every closure in them, including those told only in an inspector's notes (`nm-health agencies told` lists them) | Not started |
| 17 | Update every agency daily, asking only for what is new; keep inspections a source has since dropped; back up each download; warn when a source goes quiet | **Mostly built.** `nm-health agencies update` refreshes every agency in one go, refuses a load that lost most of its inspections, and names what failed or went quiet ([how](DESIGN.md#the-update-run)). Backups work, by hand. Running it daily waits for the hosting |

## Part 3: Ask

22 letters and requests are written, with who gets each: [asks.md](asks.md). The biggest goes to HS GovTech, the vendor
behind MyHealthDepartment and HealthSpace, whose sites cover about 34 million people. Answers take weeks, so these can
start any time.

## What needs David

1. Step 11: is it OK to push this work and open a pull request?
2. Step 12: the hosting, and data with no page per inspection.
3. Step 8: Iowa's terms.
4. Part 3: which asks to send, and in whose name.

## Where the details are

| For | Read |
|---|---|
| Each state: what to go after and how | [attack-plan.md](attack-plan.md) |
| Why this order, hosting and cost | [expansion-plan.md](expansion-plan.md) |
| What to know about each loaded source, and how to add one | [agencies.md](agencies.md) |
| The letters to agencies | [asks.md](asks.md) |
| Backups | [backups.md](backups.md) |
| Why it is built this way | [DESIGN.md](DESIGN.md) |
