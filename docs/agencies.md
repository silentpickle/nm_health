# Other agencies, on this computer

Loads other agencies' inspections into one SQLite database and serves pages from it. Local only: nothing here is
published, and the live Albuquerque site doesn't use it. Why it works this way:
[DESIGN.md](DESIGN.md#many-agencies-one-database).

```bash
uv run nm-health agencies fetch            # download every agency (name some to do only those: fetch austin chicago)
uv run nm-health agencies load             # read the downloads into data/inspections.db
uv run nm-health agencies serve            # pages at http://localhost:8795
uv run nm-health agencies sort             # after changing subjects.py: sort every citation again, list what's left
uv run --env-file secrets.env nm-health agencies backup    # copy finished downloads to R2 (backups.md)
```

Many sources answer a few places at a time, so a first fetch takes hours; Phoenix takes a day and a half. A stopped
fetch picks up where it left off, and later ones ask only for what is new. Agencies that share a server are fetched one
after another, never at once:

| Server | Agencies |
|---|---|
| healthinspections.us | Rhode Island; Montgomery County, Pennsylvania; Philadelphia; Camden County; Fargo; Washington, DC; Tulsa. It answers "busy" (503) when asked faster than about every two seconds |
| inspectionsonline.us | Kansas City; Clay County, Missouri; Weber and Morgan counties, Utah; Missoula, Gallatin, Flathead, and Lewis and Clark counties, Montana; eastern and southeastern Idaho |
| public.cdpehs.com | North Carolina, Kentucky, Salt Lake County, the Illinois counties, Delaware County, Pennsylvania |
| safefoodinspection.com | South Dakota, Vermont, Wyoming |

Settings are in `[agencies]` in `config.toml`. The list of agencies is `nm_health/agencies/registry.py`; the home page
shows how many places and inspections each has and its newest date.

## What to know about each source

Every agency's page shows its own caution. These matter most:

| Agencies | What's missing |
|---|---|
| Alameda, Allegheny (Pittsburgh), Anne Arundel, Boulder, Los Angeles County, St. Louis, Cambridge | Data stops between July and November 2026. `nm-health agencies quiet` names them. Check whether it moves again before publishing |
| New York State, Delaware, Cambridge, Anne Arundel, Rhode Island, southwest Idaho; Oakland, Wayne and Washtenaw counties; Salt Lake County; the Illinois counties; Delaware County, Pennsylvania | No overall result, so inspections show without a grade, except Salt Lake County's closures |
| Chicago, McKinney, Mobile County, St. Louis, Louisville, Austin, Sioux Falls, Pima County (Tucson), Livingston County, North Carolina, Kentucky | Closures aren't marked |
| Rhode Island | The state's server fails on two pages of its list, so up to 10 places are missing. Some places' newest inspection is on the list but not served |
| Omaha | Letters only; an F is a closure, but reopenings aren't given. The violations are in each linked report. Its "Score" column is how well the address matched the map, not an inspection score |
| Southwest Idaho | The rating is withheld on purpose. The site opens with a notice headed "Disclaimer" (how to search without signing in) that asks for Accept; the data answers without it |
| Oakland, Wayne, Washtenaw and Livingston counties | Can be posted weeks late, and long rule names arrive cut short |
| Oakland County | One inspection from March 1 to April 19, 2026: the county's list is empty for those weeks |
| Baltimore County; Long Beach, California | Closures and reopenings only |
| North Carolina | Scores and grades only. Violations are on a page per inspection, which the state's file doesn't link to. Buncombe County (Asheville) isn't on the site |
| Kentucky | Each place's latest inspection and follow-up only. Pools, hotels, trailer parks and tattoo shops are mixed in. Those we can tell are left out ([how](DESIGN.md#only-food-inspections)); a hotel with nothing cited stays |
| Pennsylvania | "In compliance" can include violations, if the serious ones were corrected on the spot. "Out of compliance" means another inspection follows, not a closure |
| Wyoming | The state doesn't define its In and Out. It says it lists routine inspections only, but complaints and reviews are there too; follow-up visits aren't. Pools are mixed in, and left out where we can tell |
| South Dakota, Vermont | A score out of 100. Vermont needs 70 and no uncorrected critical violation to pass; South Dakota sets no passing score. Vermont's violations are only in its PDF reports |
| Pennsylvania, Arkansas, North Dakota, South Dakota, Vermont, Wyoming | Closures aren't marked, and the links go to the state's search page, not the single inspection. Vermont, South Dakota and Wyoming are one server: fetch them one after another |
| Arkansas, North Dakota | No overall result. North Dakota mixes in hotels and campgrounds, and promises only each place's two newest inspections |
| Salt Lake County | The score counts violation points, so lower is better. Its list of closures drops a place six months after it closed, or two weeks after it reopened. So a report that suspends the permit (rule 7.4.4) is shown closed too: the county's brochure says a suspended place must stop operating |
| North Carolina, Kentucky, Salt Lake County, the Illinois counties; Delaware County, Pennsylvania | All on one server: fetch them one after another. A first fetch of the counties and Salt Lake takes hours; later ones ask only for what is new |
| Florida | Seven district files hold the year since July 1; each year before is one workbook, posted some time after it ends. For the first weeks of July the fetch may fail on a workbook that isn't there yet, and what is loaded stays |
| Mississippi | Letter grades only: no violations or closures |
| Sioux Falls | Each place's two newest scores only |
| Alabama | Each place's latest score only, with no violations. Closures come from the state's own list of the last 90 days, which says most places reopen within hours. A score below 60 isn't shown as closed: the rule closes such a place, but the score doesn't say this one shut. Scores leave out Jefferson and Mobile counties; the closings don't say their county |
| Maricopa County (Phoenix) | Violations only where the county counts a priority one, grades B to D, or notes a re-inspection. Each permit is looked at once a month, so an inspection can take that long to appear. A few reports count a priority violation and describe none; the page says so. Trainings for the staff are listed among the inspections and left out. An inspection with the purpose "Food Immediate Suspension" is shown closed ([Environmental Health Code](https://www.maricopa.gov/DocumentCenter/View/5500/Chapter-1---General-Provisions-PDF), chapter I, regulation 7: the closed sign stays up until the violation is corrected). On that day it comes last unless another report says the suspension was lifted or the re-inspection was completed. "Suspension lifted" is our result for a later inspection whose comments say so and that has no letter grade; 24 of 102 suspensions (2026-12-26) have no word of reopening. The county's map layer says any use accepts its terms, so it isn't used |
| Washington, DC | No grade. A closure is told only in the inspector's comments ("SUMMARY SUSPENSION"), and a later inspection says the license is restored, or not. A few places have no such word after a suspension. Mobile vendors are listed under people's names at home addresses, so they show as "Mobile vendor" and a number |
| Philadelphia | The place pages give item numbers; their names come from the city's report form (`philadelphia_form.py`). Its search stops at 100 places without saying so, so a full day is asked by type of place. Food carts are listed as owner, business and vendor number; the owner is left out where the listing's shape shows which part that is, but a few stalls list only a person's name. Closures are told only in notes, and many cover part of a place or its tobacco sales, so none is shown closed. Items over 56 have no names on the form, only the heading "Philadelphia Ordinances" |
| Camden County, New Jersey | "Unsatisfactory" means the health officer asks the place to stop operating; the data doesn't say whether it did |
| Tulsa | "Compliant" can include violations. Four inspections called compliant also record the action "Voluntary Closure", and are shown closed. "Non-Compliant" (about 1 in 175) is shown as failing, not closed: another visit follows within weeks. Only places typed as food are kept. The search lists an inspection at once, but its page shows it about two weeks later |
| Montgomery County, Pennsylvania | An order to close is only in the inspector's overall comments, which name people and aren't saved |
| Fargo and the nine inspectionsonline.us agencies | No overall result and no closures. Most of the nine keep a score or grade in the page but hide it from visitors, so it is never read |
| Farmington Valley, Connecticut | Letter ratings since January 2025, with no violations or closures. A U means unsatisfactory, not closed |
| Evansville, Indiana | Weekly PDFs, restaurants only. Until September 2026 the county dated only the clean inspections, so those weeks are left out whole: shown alone they would look spotless |
| Monmouth County, New Jersey | Each place's latest inspection only. The violations are in the linked PDF, which isn't read: its forms come in several layouts that can't be checked against themselves. The county doesn't define "Incomplete" |
| San Bernardino County | A place is shown closed when the county's list says so, or when the report cites its item "Permit suspension"; its guide calls any score under 70 "Closure". Violations are read from each PDF and must add up to the score |
| Fresno County | No score or result. A report stamped "Facility Closed" is shown closed; reopenings are only free text, so they aren't read. About 2,100 reports a year have no standard title and are mostly handwritten scans, so they aren't read either: complaints, summer meal sites, a few closings. Home kitchens are left out |
| San Diego County | Home kitchens and cottage food businesses are left out: they are private people's homes. "Self Closed" means the place chose to stay shut that day |
| Snohomish County (Everett), Washington | No result, and closures aren't marked. Its page doesn't show the violation points it sends, so they aren't read |
| Ventura County, California | No grade or score. The county also lists its closures with reopening dates ([suspended](https://eco.vcrma.org/#/pa3/search), [owners' own](https://eco.vcrma.org/#/pa4/search)). On 2026-12-25 ours matched all 162 suspensions and 51 of 52 owners' closures; A-1 Mart's isn't in its inspection record. A suspended permit or an owner's own closure is shown closed, though it may cover only part of a place, such as its bar. A follow-up can end without recording the permit reinstated, and is shown with no result. Home kitchens are left out by their permit's description; the saved search answers still list their addresses |
| Baltimore City | Closures and reopenings only, so a place that isn't listed hasn't been shown to be clean. The city gives no reopening date for some |
| Oklahoma outside Tulsa County | No result and no closures, and its Notes column is always blank. It highlights hand washing and licenses as causes of illness, but not food temperatures. No search by date: every fetch opens all of about 20,000 places, about 14 hours |
| Dayton, Ohio | Read from the state's PDF form. A report that doesn't agree with itself is left out by name, as are visits where nothing was inspected. About 1 inspection in 12 is filed with every box of the form blank; it is shown, and says so. A place's second report on one day isn't listed by the site's search, so it would be missed |
| Brazos County (Bryan and College Station), Texas | A score only: no grade or result word, no inspector's comments, and nothing that says a place closed or had its permit suspended. Some reports print "PS" or "NS" in place of a score and explain neither; a "PS" routine inspection with a follow-up has been seen, so ask the county what it means before publishing. "Follow-up: yes" is shown as the report's mark, not as fixes owed. Item 47, "Other Violations", comes with no description. Pre-opening and walk-through permit checks are left out, as are permits with no number. Only retail and mobile food permits are read. A mobile unit's address may be someone's home |
| Sonoma County, California | The result is the placard ticked on the report: green is a pass, yellow a conditional pass, red closed. Mobile food reports have no placard box, so they show no result and a mobile unit's closure would not show; a mobile address is the county list's, with no city or ZIP. Reinspections on the short form type their result in words. Cottage food (home kitchen) reports are filed here too; they are a form the reader doesn't take, so none is shown, though the saved search results still hold their names and addresses. The county's firewall refuses a search for "¡", so a place whose name starts with it would be missed. Scanned reports (no text layer) and other papers filed as inspections (lab results) are left out, not read by OCR. The permanent form's typed violations are checked item by item against its ticks, the mobile form's by count only, the short form's not at all; a report that disagrees shows its result and says the violations weren't read. Only "Inspections - FOOD" documents are read: temporary event inspections are left out, and so are "Enforcement - FOOD" papers. The county's search has no date filter, so every document is listed by the first character of the name; a name starting with a character the fetch doesn't ask for, or a document filed with no name, would be missed. A red placard is the county's closure in a report. Its enforcement letters are scans and are not read: the three looked at were about permit renewals, one a demand to cease operating a food truck, which does not show here. Links go to the county's search page, not to the report |
| Greene County, Ohio | Lists a place's variance papers ("HACCP plan on premises") among its violations; they are shown as printed |
| Mahoning County (Youngstown), Ohio | Its site shows only about the last six months, though it says since 2019. A closure is told only in the inspector's notes ("the operator voluntarily closed"), so it is shown there and not as a result |
| Madison, Wisconsin | Says only whether the department will come back. "No Reinspection Required" isn't defined and can come with an uncorrected violation, so it isn't shown as a pass. "Immediate Suspension" is shown closed: the department says a place with a suspended license must stop at once. Three inspections that ordered a place closed say so only in the notes, under "Reinspection Required" |
| Alabama, Kentucky, Beaumont, Farmington Valley, Evansville, Long Beach, Monmouth and Mahoning counties | Their sites drop or replace older inspections. A new download keeps ours and marks them as no longer listed. The same goes for Salt Lake County's closings and reopenings |
| Los Angeles County | More than 700 inspections, 11 of them with an A, cite item 52, "Permit suspended, revoked, or modified", and are shown closed that day. The county's [inspection guide](http://publichealth.lacounty.gov/eh/inspection/retail-food-inspection-guide.htm) marks it when a permit was suspended or revoked, or a place closed for having none; 93% of them have a violation of 11 points or more, against 5% of other B and C grades. The county's site refuses scripts, so the guide was read in a search engine's copy: open it before publishing. Visits that reopen a place aren't in the data |
| Minneapolis | Seven inspections cite the rule on closing a place at once. The file doesn't say whether the place closed |
| St. Louis, Los Angeles County, Clark County | No link to the single inspection, only to the dataset or lookup |

Where an agency doesn't define a result word, its module lists the word in `undefined` and the pages mark its meaning as
our reading: Tulsa, Madison, Maricopa and Pima counties, Cincinnati, Fairfax County, Beaumont, Detroit, St. Louis, Wyoming,
Livingston County, and the letters some Kentucky counties add to a score. Ask them before publishing.

## Tried and passed over, 2026-12-22 and 23

| Source | Why |
|---|---|
| Bucks County, Pennsylvania | Its site has 357 inspections for March 2026 and none since |
| Provo (Utah County) | Its search is broken: "The database is not full-text indexed" |
| Georgia, Louisiana | The portal answers scripts but gives five places at a time: roughly 45,000 requests for Georgia. Ask the state for a file, or agree a slow schedule |
| Prince George's County, Maryland | 21 inspections in 12 months; the dataset is no longer kept up |
| Columbus, Ohio; Kitsap County, Washington | Current status or score only, with no inspection date |
| Berkeley, California | Counts of violations only |
| El Paso, Texas | Its search asks the visitor to accept a disclaimer first, and its closing score is stated two ways |
| Maine | A CAPTCHA on the search |
| Jefferson County, Alabama (Birmingham) | Newest score only, 50 places a page, through a form |
| Springfield, Missouri | The last seven days only, ten at a time |
| Thurston County, Washington | One page of tables pasted from Word, with the newest inspection only |
| Harris County, Texas | Its service sends owners' phones, emails and an ID number with every place. Waits for a [decision](attack-plan.md#what-only-david-can-do) |
| Dallas | Its site doesn't answer, and its open data stopped in February 2024 |
| Indianapolis | Its site answers with an error (502). Try again in 2027 |
| Naugatuck Valley, Connecticut | Handwritten, scanned reports that text recognition garbles |
| Boston; Wake County, North Carolina | Their servers tell bots to stay out. Wake County is loaded from the state's site instead |

## Add an agency

1. Check its `robots.txt` and terms, and note the source in [inspection-sources.csv](inspection-sources.csv).
2. Write `nm_health/agencies/<name>.py` like its neighbours: `STATUSES`, `fetch`, `read`, `AGENCY`. Name the columns to
   fetch, leaving out owners, phone numbers and inspectors. Give every visit a link to its source.
3. Look up what each result word means and link the agency's own page. If it doesn't say whether a place may open, use
   `Doors.UNKNOWN`.
   List words it doesn't define in `undefined`.
4. List it in `registry.py`, then `fetch` and `load`. Read what `load` says it left out.
5. Compare the count and a few inspections with the source.
   Set its `state`. If the agency gives no town of its own, look at the towns read from its addresses.
6. Add a few real rows to `tests/agency_samples/<id>.json`, run `uv run python -m tests.test_agency_readers`, and read
   the new part of `tests/golden/agency_visits.json`.
7. Run `sort`. If a common wording of the new agency has no subject, add its words to `subjects.py`
   ([how it decides](DESIGN.md#every-citation-gets-one-plain-subject)).

## Loose ends

What is still unread or unclear in downloads already loaded, as of 2026-12-26:

- **Phoenix:** 2 reports describe none of the violations they count, and the county couldn't show 5. The next download
  asks for those again.
- **San Bernardino:** 146 of 18,815 inspections show their result but not their violations, and 76 say the county posted a
  blank report. The next download reads or drops about 80 of the 146: their forms are known now.
- **Brazos:** 16 of 2,035 reports show "couldn't be read": the county's own form lacks items its score counts. 65 print
  "PS" for a score; ask the county what it means.
- **Sonoma:** 46 of 4,913 inspections show their result but not their violations. Look at whether a report ever ticks
  "Permit suspension; facility closure required" without a red placard. Its short form can leave the result empty and tell
  of a closure only in a comment (Pho Sonoma, 2026-09-28).
- **Accela:** the local branch `accela-reader-waits` holds the reader for San Joaquin and Tacoma, which waits for David.
