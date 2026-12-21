# Status flows: one map for every inspector, and what Rio Rancho needs

Started 2026-12-21. A working map: nothing here is built, and only the source rule (section 2 below) is decided.
Anything marked **(inferred)** or **(unverified)** is not stated by a source we read.

**In short**

- The City of Rio Rancho does not inspect restaurants. The New Mexico Environment Department (NMED) does, as it does
  everywhere in the state except Albuquerque and Bernalillo County. Adding Rio Rancho means adding the state's system.
- The state publishes no inspection results that we could find. Getting the data is the blocker, not the code.
- Green and closed are nearly universal, with one catch each. A state "Approved" can still owe corrections, and
  "closed" has three meanings: ordered shut, shut voluntarily, and out of business.
- The middle gets simple once each result answers two separate questions: **are the doors open?** and **what is still
  owed?** A colour tries to answer both at once, which is why no two agencies' colours line up.

## The common map

```mermaid
stateDiagram-v2
    direction TB
    state "1 Good standing<br/>open, nothing owed" as good
    state "2 Open, fixes owed<br/>passed, corrections due" as owed
    state "3 Open, failing<br/>must be re-checked" as failing
    state "4 Closed for health<br/>doors shut until cleared" as closed
    state "5 Left the system<br/>out of business, permit ended" as gone

    [*] --> good: inspected
    good --> owed: lesser violations
    good --> failing: serious violations
    good --> closed: immediate hazard
    owed --> good: fixes confirmed
    failing --> good: re-check passes
    failing --> owed: re-check, some left
    failing --> closed: gets worse
    closed --> failing: reopens, still failing
    closed --> owed: reopens, some left
    closed --> good: reopens clean
    good --> gone
    closed --> gone
```

| Common state | Doors | Owed | Albuquerque | State (NMED), so Rio Rancho |
|---|---|---|---|---|
| 1 Good standing | Open | Nothing | Approved | Approved, with Follow-up and Corrective Action Response both "No" |
| 2 Open, fixes owed | Open | Corrections | Conditional Approved | No such status. Approved, with Follow-up or Corrective Action Response "Yes" **(inferred)** |
| 3 Open, failing | Open | Re-inspection | Unsatisfactory Re-Inspection Required | Unsatisfactory (open: **inferred**, see below) |
| 4 Closed for health | Closed | Re-inspection before reopening | Closure Re-Inspection Required | Immediate Closure; Voluntary Closure; permit suspended |
| 5 Left the system | Closed | Nothing | Not in the weekly report | "Permanently closed" in a newspaper's list; permit revoked |

Rules for using it:

- Show the agency's own word, always. The common state only decides grouping, colour and counts.
- State 3 is **open**. It never appears under "closed".
- "Doors" needs a third value, **unknown**. Score-only cities don't say, and a guess would be a false statement.
- Voluntary closure is state 4, but its label must not say the place was ordered shut.
- State 5 is not a health result. Neither is a permit notice (unpaid fee, no valid permit).

## How the two systems differ

| | Albuquerque | State (NMED) |
|---|---|---|
| Outcomes | Four grades from a score: 85+, 75-84, 65-74, 64 or less [A1] | Four boxes on the form, no score: Approved, Unsatisfactory, Immediate Closure, Voluntary Closure [S1] |
| What makes it "Unsatisfactory" | The score | Any priority item out of compliance, or a repeat of any item within 25 months. The sticker "may" be posted, so it is the inspector's choice [S2] |
| Time to fix | Unsatisfactory lasts at most five working days [A1] | Priority items: on the spot, or up to 72 hours. Priority foundation: up to 10 days. Core: up to 90 days [S3] |
| Reopening | After corrective actions are completed [A1] | Suspended permit: re-inspection within 2 business days of a written request; back as soon as the hazard is gone [S3] |
| Stickers at the door | Green, yellow, orange, red | "Approved" and "Unsatisfactory" are the only two the rule names [S2] |
| How often | Not checked | At least once a year [S3] |

- **Does a state "Unsatisfactory" place stay open?** The rule never says so in one sentence. It orders operations to
  stop only for an imminent hazard or a suspended permit, and the form has separate closure boxes. So: open
  **(inferred)**. Ask NMED to confirm before publishing it.
- **Albuquerque's own pages disagree on colour.** Its flyer gives Unsatisfactory a red sticker and Closed an orange
  one [A1]; its results page has them the other way round [A2]. Key on words, never on colour.
- The state form is dated 2016 and the rule was amended effective October 1, 2026. The form may have changed since.

## What Albuquerque places really do next

From the archived weekly reports: each permit's next result, when it came within 14 days.

| From | Next: Approved | Conditional | Unsatisfactory | Closed again | Total | Median wait |
|---|---|---|---|---|---|---|
| Closed | 13 | 7 | **26** | 2 | 48 | 1 day or less, except closed again (3 days) |
| Unsatisfactory | 29 | 9 | 0 | 1 | 39 | 4 days to Approved |
| Conditional | 46 | 0 | 0 | 0 | 46 | Same day |

- More than half of closed permits reopen as **Unsatisfactory**, not Approved. "Closed, then green" is the minority
  path (13 of 48), so any map that draws only that arrow is wrong.
- Conditional clears fast: every one re-checked within 14 days was Approved, usually the same day.
- Limits: 19 archived reports, with gaps, so a missing next result is not a place that never recovered. The reports
  give no times. Where two results share a day the order is our assumption (docs/assumptions.md); that covers 22 of the
  48 closures. Leaving those out, Unsatisfactory still leads: 16 of the other 26.

## Do other cities fit?

Only the words already recorded in [other-cities.md](other-cities.md); nothing new was checked.

| Place | 1 Good | 2 Fixes owed | 3 Failing | 4 Closed | Doesn't fit |
|---|---|---|---|---|---|
| San Francisco | Pass | Conditional Pass | none | Closure | |
| Chicago | Pass | Pass w/ Conditions | Fail (doors unknown) | not separate | Out of Business is state 5; No Entry and Not Ready are not results |
| King County | by grade | by grade | by grade | its own yes/no field, `inspection_closed_business` | Grades don't say what is owed |
| New York City | grade A | grade B or C (doors unknown) | | in `action` (unverified) | Z and P mean "pending" |
| Austin | 90+ | 70-89 (doors unknown) | under 70 (doors unknown) | not recorded | Score only |

King County already keeps "closed" apart from the grade, which is the split this map proposes.

## What Rio Rancho would take

### 1. Get the data (blocks everything else)

- **No online lookup or weekly report was found** on NMED's food pages, and its rule treats reports as public documents
  given to whoever asks [S3].
- **Newspapers get lists.** The Rio Rancho Observer printed Rio Rancho-area results for June 2023, with 53 entries and
  some inspector notes [N1]. The Santa Fe New Mexican prints regular lists for Santa Fe [N2]. Neither says how it gets
  them, but it suggests NMED already produces something to ask for **(inferred)**.
- **Records request.** NMED's portal needs no account, and electronic records under 1,000 pages are free [S4].
- **Don't use Enforcement Watch as inspection results.** NMED's downloadable case list has Rio Rancho food rows, but no
  outcome or violation [S5]. Las Cruces rows in the same data were unpaid permit fees [N3]. "Has a case" is not
  "failed inspection".

First step, a small pilot. File at <https://nmenv.justfoia.com/publicportal>; the how-to is in [ipra.md](ipra.md).

```
Under the New Mexico Inspection of Public Records Act (NMSA 1978, 14-2-1 et seq.), I request electronic copies of
these existing records from the Environmental Health Bureau:

1. Any existing list, report or export of food establishment inspections in Rio Rancho, NM, for
   October 1 to November 30, 2026, including any such list provided to news organizations.
2. The completed Food Establishment Inspection Report for each food establishment inspection in Rio Rancho, NM,
   from November 1 to November 30, 2026.

Please send them in the format they already exist in. If item 2 is over 1,000 pages, please tell me the page count
before copying and I will narrow it.
```

Also ask the Rio Rancho field office (505-771-5980) two questions: can a standing copy of the list be sent each
month, and does an Unsatisfactory place stay open?

### 2. Source rule: decided

Reports the state releases to us on request are accepted as a source (David, 2026-12-21). We host each one and label it
"released by NMED on request", with the date; the rule is in [assumptions.md](assumptions.md).

Before hosting the first one, look at what it shows. The state form has fields for the business's phone and email and
for the signatures of the person in charge and the inspector [S1]. The site already removes phone numbers and emails
from the text it quotes, so decide whether the hosted copy needs the same.

### 3. Change the code

| Area | Today | Needed |
|---|---|---|
| Status meaning | `signals.py` and `viewmodel.level` look for words such as "closure" and "approved" | One table per agency: its exact word → common state, doors, owed. An unknown word is an error, not a grey "other" |
| Inspection record | No agency; no "owed" fields | Agency, follow-up yes/no and date, corrective action yes/no and date |
| Reader | City weekly PDF, two layouts | A reader for whatever the state sends. Can't be sized until a sample arrives |
| Place matching | Strips only "ALBUQUERQUE, NM"; city permit numbers | City per place, and permit numbers kept separate per agency |
| Coverage | A day is covered when a city report covers it | Coverage per agency, or Rio Rancho looks quiet when we simply have no report |
| Map | One Albuquerque basemap; dots use coordinates from the city's feed | A Rio Rancho basemap (the `citymap` tool takes a box and a boundary name) and a source of coordinates |
| Wording | "The city", City of Albuquerque and the Journal are written into the pages | Agency name from settings, plus the state's own explanation on About |

What today's code does with the state's words, run on 2026-12-21:

| Word | Read as | Right? |
|---|---|---|
| Approved | Approved | Yes, but loses "follow-up owed" |
| Unsatisfactory | Open, failing | Yes |
| Immediate Closure | Closed | Yes |
| Voluntary Closure | Closed | Yes, but looks ordered |
| Permit Suspended | Other, not closed | **No: the place is shut** |
| Permanently closed | Other | Needs state 5 |

### 4. Things to watch

- NMED stopped routine inspections in late April 2026 for lack of money, and the governor ordered them resumed on
  April 29 [N4]. A gap in state data can be a budget gap.
- A small part of Rio Rancho may lie in Bernalillo County, which NMED does not cover **(unverified)**.
- One business, such as a food truck, may turn up under both agencies **(unverified)**.

### Order of work

1. File the pilot request and call the field office.
2. Build the status table for Albuquerque alone, with no visible change, and test it against today's output.
3. When a sample arrives: check it for personal details, write the reader, then add the agency to
   records, places, coverage and pages.

## Sources

Read 2026-12-21 unless noted.

- [A1] City flyer, "How are health inspections changing?":
  <https://www.cabq.gov/environmentalhealth/documents/health-inspections.pdf>
- [A2] City results page: <https://www.cabq.gov/environmentalhealth/food-safety/restaurant-inspection-results>
- [S1] NMED Food Establishment Inspection Report form, Feb 2016:
  <https://www.env.nm.gov/wp-content/uploads/sites/9/2019/10/FoodEstablishmentInspectionReport_021716FinalRev01.pdf>
- [S2] 7.6.2.8 NMAC, subsection D(4), amended October 1, 2026, linked from
  <https://www.env.nm.gov/foodprogram/food-regulation/>
- [S3] NMED 2026 Retail and Manufactured Food Field Guide, same page: sections 8-401.10 (frequency), 8-403.50 (public
  document), 8-404 to 8-406 (time to fix), 8-904 (suspension). The guide is not the official rule text.
- [S4] NMED public records page: <https://www.env.nm.gov/public-record-request/>
- [S5] NMED Enforcement Watch: <https://www.env.nm.gov/enforcement-watch/>. Only the start of each file was read.
- NMED jurisdiction: <https://www.env.nm.gov/foodprogram/food-faqs/>; Rio Rancho office:
  <https://www.env.nm.gov/contact-us/>
- [N1] Rio Rancho Observer, July 11, 2023:
  <https://www.rrobserver.com/business/restaurant-inspections-for-june-2023/221643>
- [N2] Santa Fe New Mexican, "Santa Fe-area food service inspections, Oct. 19-Nov. 1":
  <https://www.santafenewmexican.com/news/local_news/santa-fe-area-food-service-inspections-oct-19-nov-1/article_f4ca944a-71a6-4581-b00d-5ec7bc9e2ac8.html>
- [N3] Las Cruces Sun-News, September 14, 2026:
  <https://www.aol.com/articles/las-cruces-restaurants-were-operating-090309865.html>
- [N4] KOAT, April 28, 2026:
  <https://www.koat.com/article/new-mexico-halts-routine-restaurant-and-pool-inspections-amid-budget-shortfall/71148328>;
  the order to resume, from search summaries only:
  <https://www.koat.com/article/governor-order-food-health-inspections-resume/71173414>
