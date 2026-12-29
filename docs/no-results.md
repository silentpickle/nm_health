# When we don't have results: what to say, and how to get readers on our side

Written 2026-12-23 as a proposal. Since 2026-12-29 the pages for every agency name the gap first: a search for a big
city we lack, or its state's page, says so and who inspects there ([how](DESIGN.md#places-by-state-and-town)). The rest
is still a proposal: the request to copy, the line on each place page and the "Tell us" link.

## Recommendation

**Answer the reader's real question first, then hand them something useful to do.** Three changes:

1. **Name the gap before showing anything else.** Search "Rio Rancho" in the local preview today and you get 20 places
   in other cities, 14 of them in Pomona, California. It should say first: we don't have Rio Rancho, here is who does.
2. **Use one plain grey notice everywhere.** It says what's missing, who has it, and what the reader can do now. Never
   green, yellow, orange or red.
3. **Say what each agency leaves out on the place page too.** Today that explanation is only on the agency page, and
   most people will arrive at a place.

**To win readers over, start with help that costs nothing:** who holds the record, a request they can copy, and "ask the
place to show you its last report". Leave emails, counters and photo uploads for later.

**Do this first:** the search fixes (done) and the Rio Rancho notice (big cities done; Rio Rancho isn't one of the 200).

## What happens now

| Where | What the reader sees |
|---|---|
| Live site, Places search with no match | A count of zero and an empty list. The page header names the City of Albuquerque, but nothing says who inspects next door |
| Local preview, search with no match | "No places found." |
| Local preview, a city we don't have | Places elsewhere with those words in the name or street. "Boston" finds Boston Lobster Feast in Orlando |
| Local preview, `/rio-rancho/` | "Nothing here" |
| Agency page | One line on what the data leaves out. This works well |
| Place page | None of that line. "No overall result given" stands with no explanation |

**Two search problems cause false "not founds":**

- **Apostrophes count.** On Albuquerque's page, "mcdonalds" finds 5 places and "mcdonald's" finds none. "mcdonald" finds
  all 18. About 39,000 of the 284,974 names on file have an apostrophe. The live site's search has the same flaw.
- **A place with no inspection in the last 12 months is never loaded.** So we can't tell "not inspected lately" from
  "never heard of it", and the wording must not pretend we can.

## The seven kinds

People are from the top 200 metros (267 million in all) and overlap: a metro often has several kinds. Only Albuquerque
is public; the local database holds agencies covering about 83 million.

| Kind | How big | Truth |
|---|---|---|
| **1. Not added yet** | About 35M people readable now, plus some of 42.5M in 51 metros still to test | Our backlog |
| **2. Not posted online** | 4.9M people in 9 metros, Rio Rancho among them | The agency has it; ask |
| **3. Not found yet** | 38.1M people in 58 metros | We looked and may have missed it |
| **4. Online, but not ours to copy** | About 58M people: 47.9M in 62 metros, plus Georgia and Louisiana | Readers can look; our program shouldn't |
| **5. Part of the picture** | Most agencies loaded; see below | The data leaves something out |
| **6. Place not found** | Can't be counted | Several causes, and we can't tell which |
| **7. The record has stopped** | 5 agencies, 29,737 places | Old, not wrong |

Kind 5, from the local database (41 agencies, 284,974 places):

| What's left out | Agencies | Places |
|---|---|---|
| No overall result | 9 | 50,694 |
| No closures on file. For most, the data can't show one | 23 | 120,187 |
| No violations in our copy. South Carolina and Omaha link to a report that has them | 9 | 59,490 |
| Closures and reopenings only (Baltimore County) | 1 | 102 |
| Each place's two newest scores only (Sioux Falls) | 1 | 1,389 |

Also, 26,287 inspections have **neither a result nor a violation listed**. The page shows a date and nothing else.

## What to say

**Everywhere:** no results never means clean, dirty, closed, uninspected or hiding something. Say "we haven't found",
not "they refuse".

### 1. Not added yet

Shown on: the city's page, and above search results when the search names the city.

> **Philadelphia isn't here yet**
> The Philadelphia Department of Public Health posts its food inspections online, and adding them is on our list.
> *Until then:* [Look a place up on the city's site](https://philadelphia-pa.healthinspections.us/philadelphia/)

- **Never imply** a date, or that the agency is at fault.

### 2. Not posted online

Shown on: the same places, and as a labelled area on the map.

> **We don't have Rio Rancho's results, but you can ask for them**
> The New Mexico Environment Department inspects food places here. We haven't found its results posted online. The
> reports are public records, and anyone may ask for one.
> Having no results here says nothing about any place, good or bad.
>
> *What you can do*
> - **Ask the place** if you can see its last inspection report.
> - **Ask the state.** It's free for most electronic requests, and you don't need an account. The usual deadline is 15
>   days.
>
> *A request you can copy*
> Under the New Mexico Inspection of Public Records Act, I request electronic copies of the two most recent food
> inspection reports for: [name of the place], [street address], Rio Rancho, NM. Please send them in the format you
> already have. If part of a report can't be released, please send the rest.
>
> The state requires your name, address and phone number. Your request may become a public record too, so leave out
> anything private.
> [Open the state's request page](https://nmenv.justfoia.com/publicportal). Rather call? Rio Rancho field office,
> 505-771-5980.

- **Never imply** that the state is hiding results.
- **Optional, and kind:** "The bureau's 35 inspectors do about 17,500 inspections a year"
  ([Governor's office, April 2026](https://www.governor.state.nm.us/newsroom/release-governor-orders-health-food-inspections-to-resume-100002970)).

### 3. Not found yet

> **We haven't found New Haven's results**
> We looked for food inspection results online and didn't find any. We may have missed them.
> *What you can do:* Know where they are? Tell us. You can also ask the local health department for a place's last report.

- **Never imply** that nothing exists, or name an agency we haven't confirmed.

### 4. Online, but not ours to copy

> **Tennessee's results are online, but not here**
> The state posts them on a site that asks automated readers like ours to stay out. We follow that, so we'd need
> permission to show them here.
> *What you can do:* [Look a place up on the state's site](https://inspections.myhealthdepartment.com/tennessee)

- For a CAPTCHA: "The state's search checks that you're a person, so our program can't read it."
- For a block: "The site turns away automated readers like ours."
- **Never imply** that we have asked, until we have.

### 5. Part of the picture

On the agency page, six fixed lines: date, result or score, what the inspector found, closures, reopenings, newest
inspection. Each says "Yes" or "Not in the data". On the place page, one line under the address:

| Case | Line |
|---|---|
| No overall result | Delaware lists what inspectors found, but gives no pass, fail or grade. So we don't either. |
| Neither result nor violation, on that visit | No violations are listed for this visit. We can't tell whether none were found or none were posted. |
| Scores only | Austin publishes a score for each visit, but not what the inspector found. |
| Closures not marked | This data doesn't say when a place was closed. If it was, you won't see it here. |
| Closures only | Baltimore County publishes only closures and reopenings. Other inspections aren't listed. |
| Newest two only | Sioux Falls publishes each place's two newest scores. Older ones aren't in its data. |

- **Next step:** the linked report if there is one, otherwise the agency's page.
- **Never imply** that no listed violation means clean, or that a failed place was closed. An Unsatisfactory place is
  open, with a re-check due.
- **Fix one line we already have.** Baltimore County's says "A place not listed here had none." We can't promise that:
  the place could be under another name. Use the wording above.

### 6. Place not found

> **Nothing here matches "blue moon cafe"**
> We have 1,323 places with an inspection on file from the last 12 months. A place can be missing because it's new, uses
> another name, wasn't inspected in that time, or is inspected by someone else. We can't tell which.
> *Try this:* Search one word of the name, or the street. Outside the city? The state inspects Rio Rancho and Santa Fe.

- **Never imply** the place is unlicensed, uninspected or closed.

### 7. The record has stopped

Shown on: the agency page and every one of its place pages.

> **Nothing newer than July 2, 2026**
> The county's public data has no inspection after that date, for any place. There may be newer ones we can't see.
> *What you can do:* [Check the county's own site](https://deh.acgov.org/operations/food-safety.page)

- The heading above the result becomes **Last result on file**. It keeps its colour, because it was true that day.
- **If that last result is a closure,** add: "It may have reopened since." 43 places are in this spot now.
- **Slow on purpose:** "Los Angeles County updates its data every three months. The newest inspection here is from
  September 30, 2026."
- **Our fault:** "We haven't been able to read the county's data since [date]."

**On a map,** an area without results is hatched grey with its name and "No results here yet". It never gets a dot.

## Getting readers on our side

Ranked by value for the effort.

| # | Idea | Value | Effort | Costs and risks |
|---|---|---|---|---|
| 1 | **Say who has the record and that it's public** | High | Small | Links and phone numbers go stale; check them twice a year |
| 2 | **"Ask the place for its last report"** | High | Tiny | None if worded as a favour, not a right |
| 3 | **A request the reader can copy and send** | High | Small per state | Rules differ: some states only answer residents. Keep it to one place per request, so agencies aren't swamped. We never see the reader's details |
| 4 | **"What's online where"**: one table of every area | High | Medium | Must describe, not rank. Date each row and invite corrections |
| 5 | **A page or feed of newly added cities** | Medium | Small | None: no email collected |
| 6 | **Count of people asking for a city** *(David)* | Medium | Medium | Needs a backend. Keep totals only, no names or addresses. Easy to inflate, so call it interest, not votes |
| 7 | **"Email me when it's added"** *(David)* | Medium | Large | Needs a backend, a privacy notice, unsubscribe and deletion. Email law to check |
| 8 | **Photo of the posted report** *(David)* | Low | Large | Fakes, faces, old papers, a person to review each one. Breaks today's rule that every fact links to a published or released source. **Recommend no** |

**First: 1, 2 and 3, for New Mexico only. Then 4 and 5.** Consider 6 once there is an agency to show it to.

**A fair argument for agencies:** the FDA's model Food Code already treats inspection reports as public, has places tell
customers that the latest one is available, and notes that posting results online may cut the work of answering requests
([2022 code, sections 8-403.50 and 8-304.11(K), and the annex](https://www.fda.gov/media/164194/download)). It's a
model, so check what each state adopted before saying a place must show its report.

## Order of work

1. Search: ignore apostrophes, and show notice 6 when nothing matches. Do it on the live site too.
2. Rio Rancho notice, linked from the live site's empty search.
3. Agency's gap line on place pages; the "neither" line; the Baltimore County fix.
4. A small list of cities, who inspects each, and which kind applies, so a search can name the city first. Start with
   the 200 metros. Ask which one when a name is shared, such as Portland.
5. Stopped-record notice, triggered by how often each agency normally posts.
6. "What's online where", from the same list.

## Decisions for David

1. **Approve the approach and the wording?** Recommended: yes, starting with steps 1 and 2.
2. **Send readers to the state before our own test request comes back?** Recommended: file ours first, so we know what
   the state sends and how long it takes.
3. **How can readers reach us?** GitHub is the only way now, and most people don't have an account. Recommended: a
   project email address.
4. **Link to sites we can't copy, such as MyHealthDepartment?** Recommended: yes. A person may use them.
5. **Collect anything from readers (6, 7, 8)?** Recommended: not yet, and no photos.

## To check

- Whether New Mexico requires a place to show its report. The state's field guide link gave an error on 2026-12-23.
- Whether the state publishes request text. Assume it may.
- The Tennessee link. We make no requests to that vendor, so a person should click it.
- That New Mexico still posts nothing online. Searches on 2026-12-21 and 12-23 found nothing, which isn't proof.
- Kinds 1 to 4 come from rounded shares in [coverage-200-metros.csv](coverage-200-metros.csv), made
  2026-12-21, and from [attack-plan.md](attack-plan.md). Treat them as sizes, not counts.

**Checked 2026-12-23:** the state's [records page](https://www.env.nm.gov/public-record-request/) (no account; free under
1,000 electronic pages; name, address and phone required; 15 calendar days), its
[contact page](https://www.env.nm.gov/contact-us/) (Rio Rancho phone), and its
[food FAQ](https://www.env.nm.gov/foodprogram/food-faqs/) (no jurisdiction in Albuquerque or Bernalillo County).
