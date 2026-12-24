# Attack plan: every state, what to go after and how

**The steps, in order, and where each stands: [plan.md](plan.md).** This file is the detail behind Part 1.

Written 2026-12-22. Goal: the whole state where one source covers it, otherwise two or three cities or counties. All
sources found are in [inspection-sources.csv](inspection-sources.csv).

## In short

- **39 states already have something loaded**, seven of them whole: Arkansas, Delaware, Florida, Mississippi,
  Rhode Island, South Carolina and Vermont. New York, North Carolina and Kentucky are nearly whole.
- **1 more can be built today** with nobody's permission: DC.
- **Iowa looks readable but needs a check first.**
- **10 need a yes or a records request:** Alaska, Georgia, Hawaii, Kansas, Louisiana, Maine, New Hampshire, Oregon,
  Tennessee and West Virginia.
- **Seven kinds of reader do most of the work.** The rest of [steps 2 to 9](plan.md#part-1-collect) adds about 26 million people to the 92 million loaded.

## Words used here

| Word | Meaning |
|---|---|
| **Loaded** | In the local database now. Nothing but Albuquerque is published |
| **Build** | Readable today with no permission needed; someone has to write the reader |
| **Test** | Looks readable, but one thing must be checked first; the row says what |
| **Ask** | The site tells bots to stay out, blocks scripts, or wants a CAPTCHA or a signed disclaimer. Ask the agency for a file |
| **Request** | Nothing is online. File a public records request |

## The methods

One reader often serves many places. Build by method, not by state.

| Method | Where it works | How to attack it | Effort | Proof on 2026-12-22 |
|---|---|---|---|---|
| **A. Open data** | Omaha; most of what is loaded | Page through the data service | Easy | Loaded: 33 agencies |
| **B. Hedgehog** | Tucson; southwest Idaho | One call lists every place with its last inspection date. Fetch details only where that date changed | Easy | Loaded: Tucson, southwest Idaho. Reader: `hedgehog.py` |
| **C. Sword Solutions** | Detroit's suburbs, Ann Arbor, Muskegon | Ask one county and one day at a time, 20 rows a page; then details per inspection. A longer range drops some inspections | Easy, slow | Loaded: four counties. Reader: `michigan_counties.py` |
| **D. State search form** | Pennsylvania, Arkansas, North Dakota, South Dakota, Vermont, Wyoming | Search one day at a time, then open each inspection that has violations. The sites reject a visitor whose name doesn't start like a browser's. Reader: `state_searches.py` | Medium, slow | One day in Pennsylvania: all 154 agree with the state's own export file |
| **E. CDP** | North Carolina, Kentucky, Salt Lake County, Illinois outside Chicago | Open a county's list and press its buttons as a visitor would. North Carolina gives a file per county; the rest are read page by page | Medium | North Carolina took 13 minutes, Kentucky 55 |
| **F. Tyler** | Tulsa, Philadelphia, DC, Camden, Montgomery County PA, Fargo | One server, five page designs. Search a day at a time, then open each place or inspection. Readers: `tyler_facilities.py`, `tyler_portal.py`, `tulsa.py`, `washington_dc.py` | Medium, slow | Philadelphia: 49 inspections on December 23 |
| **G. inspectionsonline.us** | Kansas City and Clay County MO; Missoula, Bozeman, Kalispell, Helena MT; Idaho Falls, Pocatello ID; Ogden UT | Search for places changed since a day. A search stops at 1,000, so split it by zip. Reader: `inspectionsonline.py` | Medium, slow | Flathead: 1,161 places changed in 12 months, found in 19 searches |
| **H. One of a kind** | Rhode Island, Alabama, Phoenix, Iowa, Nebraska and others | One reader each; see the state's row | Varies | See the row |

**Not worth more effort without a yes:** MyHealthDepartment, HealthSpace, FetchGIS and Accela. The first and third tell
bots to stay out, HealthSpace refuses our requests, and Accela showed a "verify you are not a bot" page. Asking each
vendor once could open more places than building any single reader.

**Accela, checked again 2026-12-24.** The bot check was on Boise's inspection pages. The food lookups of San Joaquin
County CA and Tacoma, a different part of the site, showed none on about 40 pages each. They refuse a form that doesn't
say which page it came from. They give each inspection's date, type and result but no violations, and the server takes 10
to 20 seconds a place, so a county takes about a day. A tested reader is on the local branch `accela-reader-waits`; no
county was downloaded. Tacoma is on the same server as Boise. Whether to go on without asking is David's choice.

## State by state

| State | Go after | Now | How, and what to watch |
|---|---|---|---|
| **Alabama** | [Whole state except Mobile and Birmingham](https://foodscores.state.al.us/) | Loaded | H. 18,453 inspections. Search by county. Shows the latest score only, so history starts when we do; closings come from the state's 90-day list. |
|  | Mobile | Loaded | A |
|  | [Birmingham](https://www.jcdh.org/SitePages/Programs-Services/Scores-Lists/Food/FoodServScores.aspx) | Build | H, low priority. Newest score only, 50 places a page. |
| **Alaska** | [Whole state except Anchorage](https://dec.alaska.gov/eh/fss/inspections/) | Ask | Blocks scripts. Ask for a regular file. |
|  | [Anchorage](https://www.muni.org/Departments/health/Admin/environment/FSS/Pages/default.aspx) | Ask | Its bot rules set conditions. Ask separately from the state. |
| **Arizona** | [Tucson (Pima County)](https://healthinspect.pima.gov/Portal/) | Loaded | B. Ratings from Excellent to Fail, with inspector comments. Closures aren't shown. |
|  | [Phoenix (Maricopa County)](https://envapp.maricopa.gov/EnvironmentalHealth/FoodInspections) | Reader written, downloading | H. Search by zip finds about 26,000 food permits; each has a plain page. Leave alone the map layer (any use accepts its terms) and the weekly report (a CAPTCHA). |
|  | [Pinal County](https://www.pinal.gov/885/Food-Safety-Program) | Ask | Blocks scripts |
| **Arkansas** | [Whole state](https://foodserviceprod.adh.arkansas.gov/Web/inspection/publicinspectionsearch.aspx) | Loaded | D. 34,934 inspections in 12 months. What was found, with no overall result. |
| **California** | Los Angeles, San Francisco, Santa Clara, Sacramento, Alameda and Marin counties | Loaded | A |
|  | [San Diego, San Bernardino, Fresno](https://www.sdfoodinfo.org/restaurants/list_restaurants.html) | San Diego and Fresno loaded, San Bernardino downloading | H. Three readers. San Diego: everything in about 17 requests, closures marked. San Bernardino: scores and closures in its lists, violations in a PDF each. Fresno: PDFs only, closures stamped on them, mixed with pools and other programs; handwritten ones aren't read. |
|  | [Ventura County](https://eco.vcrma.org/#/pa1/search) | Reader written, downloading | H. The same software and reader as Everett. Suspensions, owners' closures and reopenings are numbered entries among the violations. |
|  | [Long Beach](https://www.longbeach.gov/health/inspections-and-reporting/inspections/restaurant-closures/) | Loaded | One page of closures and reopenings in the last 12 months. Its inspections aren't online. |
|  | [Orange, Riverside, Contra Costa](https://inspections.myhealthdepartment.com/orange-county) | Ask | Orange is on MyHealthDepartment; the other two block scripts. |
| **Colorado** | Boulder | Loaded | A. The state data set it comes from runs months behind. |
|  | [Denver](https://aca-prod.accela.com/DENVER/) | Ask | Accela. Its older site stops in September 2024. |
|  | [Colorado Springs, Arapahoe, Larimer, Weld](https://inspections.myhealthdepartment.com/epcph) | Ask | MyHealthDepartment |
| **Connecticut** | [Farmington Valley (10 towns)](https://fvhd.org/environmental-health/food/food-ratings/simsbury/) | Loaded | H. One page per town, letter grades with dates since January 2025. No violations. |
|  | [Naugatuck Valley (6 towns)](https://www.nvhd.org/ratings-by-town/?city=Shelton) | Skip | H. The page gives only a date. The results are in handwritten, scanned forms that text recognition garbles. |
|  | Hartford, New Haven, Bridgeport, Stamford | Request | Nothing found online. Anyone may ask; no answer in 4 business days counts as a no. |
| **Delaware** | Whole state | Loaded | A |
| **District of Columbia** | [Washington](https://dc.healthinspections.us/) | Reader written, downloading | F. About 6,300 inspections a year. Closures are only in the inspector's comments. |
| **Florida** | Whole state | Loaded | A |
| **Georgia** | [Whole state](https://ga.healthinspections.us/stateofgeorgia/) | Ask | Readable, but five places at a time. Ask for a file. |
|  | [Gwinnett, Newton, Rockdale](https://inspections.myhealthdepartment.com/gwinnett-ga) | Ask | MyHealthDepartment |
| **Hawaii** | [Whole state](https://inspections.myhealthdepartment.com/soh) | Ask | MyHealthDepartment |
| **Idaho** | [Nampa and Caldwell (Southwest District)](https://swdh3.hedgerowsoftware.com/) | Loaded | B. The rating is hidden on purpose, so show violations and no grade. |
|  | [Idaho Falls and Pocatello](https://www.inspectionsonline.us/foodsafety/idbonnevilleidahofalls/search.htm) | Loaded | G. The inspector's words are under "Recommended resolution", mostly left blank. |
|  | [Boise (Central District)](https://aca-prod.accela.com/CDH/Default.aspx) | Ask | Accela |
| **Illinois** | Chicago | Loaded | A |
|  | [Springfield, Peoria, Madison and St. Clair counties](https://public.cdpehs.com/ILENVPBL/ESTABLISHMENT/ShowESTABLISHMENTTablePage.aspx?ESTTST_CTY=sJRNEgWYzzs%3d) | Loaded | E. Springfield alone has 24,623 rows, newest 12-21. |
|  | [Lake County; Will County](https://willcountyhealth.org/food-establishment-safety-inspections/) | Ask | Lake blocks scripts. Will has nothing online and needs a records request. |
| **Indiana** | [Evansville (Vanderburgh County)](https://vanderburghhealth.org/food-inspection-report/) | Loaded | H. Weekly PDFs in pairs, since July 2026, usable from September. |
|  | [Porter County](https://www.in.gov/localhealth/portercounty/food-service-division/food-service-inspections) | Ask | H. One PDF table a month, easy to read, but in.gov's terms allow personal use only, except as the public records law allows. |
|  | [Indianapolis (Marion County)](https://hhcwebfood.hhcorp.org/default.aspx) | Skip | Its site answers with an error (502). The county still links to it, so look again in the new year. Its terms allow only non-commercial, educational reuse, so ask first. |
| **Iowa** | [Whole state](https://safher-portal.dial.iowa.gov/safher-portal/group/public-search/page/inspections) | Test | H. List needs a browser; reports are PDFs with real text. Settle its terms first. |
| **Kansas** | [Whole state](https://portal.kda.ks.gov/Food/FoodInspectionSearch) | Ask | CAPTCHA on the search. It updates nightly, so a nightly file is a fair ask. |
| **Kentucky** | Louisville | Loaded | A |
|  | [Lexington and the other counties](https://public.cdpehs.com/KYEnvPBL/VW_PUBLIC_EST_INSP/ShowVW_PUBLIC_EST_INSPTable.aspx?COUNTY=34) | Loaded | E. Only each place's last inspection and its follow-up. Pools and hotels are mixed in. |
| **Louisiana** | [Whole state](https://la.healthinspections.us/) | Ask | Same system and same ask as Georgia. |
| **Maine** | [Whole state](https://apps.web.maine.gov/online/hip_search/health-inspection-search.html) | Ask | CAPTCHA on the search. Ask for a file. |
|  | [Portland](https://portlandmaine.gov/1228/Public-Records-Requests-FOAA) | Request | Backup if the state says no. The city acknowledges in 5 working days. |
| **Maryland** | Montgomery, Baltimore and Anne Arundel counties | Loaded | A |
|  | [Baltimore City](https://www.baltimorecity.gov/health/our-work/permits-regulations/public-health/recent-food-establishment-closures) | Loaded | H. Closures and reopenings only, with reasons. |
|  | [Howard and Harford counties](https://www.howardcountymd.gov/health/food-protection-program) | Request | Nothing online |
| **Massachusetts** | Cambridge | Loaded | A |
|  | [Boston](https://data.boston.gov/dataset/food-establishment-inspections) | Ask | Good open data, but the site turns scripts away. |
|  | [Worcester and Springfield](https://worcesterma.gov/public-records-requests) | Request | Nothing found online. They must answer in 10 business days. |
| **Michigan** | Detroit | Loaded | A |
|  | [Oakland, Wayne, Washtenaw (Ann Arbor) and Livingston counties](https://swordsolutions.com/inspections/) | Loaded | C. Some post weeks late, and Oakland has almost nothing from March 1 to April 19, 2026. |
|  | [Muskegon](https://swordsolutions.com/inspections/) | Build | C. The reader exists: add its county number, 32, and check its sample. |
|  | [Grand Rapids; Flint; Lansing](https://inspections.kentcountyhealth.org/#/home) | Ask | Grand Rapids has a broken security certificate. The other two are on FetchGIS. |
| **Minnesota** | Minneapolis | Loaded | A |
|  | [Hennepin County suburbs](https://www.hennepincounty.gov/government/about/research-data/data-requests/data-practices-requests) | Request | Nothing online |
|  | [St. Paul and the rest of the state](https://www.health.state.mn.us/data/datapractices) | Request | Nothing online. First confirm who inspects St. Paul. |
| **Mississippi** | Whole state | Loaded | H |
| **Missouri** | St. Louis | Loaded | A |
|  | [Kansas City and Clay County](https://www.inspectionsonline.us/mo/usakansascity/inspect.nsf/Search?OpenForm) | Reader written, downloading | G |
|  | [Springfield](https://www1.springfieldmo.gov/foodpermits/Default.aspx) | Build | H. Shows the last seven days only, so run it daily and build history from now. |
| **Montana** | [Missoula and Helena](https://www.inspectionsonline.us/mt/missoulamissoula/inspect.nsf/Search?OpenForm) | Loaded | G. Their grades are hidden in the page, so they aren't read. |
|  | [Bozeman (Gallatin County) and Kalispell (Flathead County)](https://www.inspectionsonline.us/mt/gallatinbozeman/inspect.nsf/Search?OpenForm) | Loaded | G |
|  | [Billings](https://myhealthdepartment.com/montana/dashboard) | Ask | MyHealthDepartment |
| **Nebraska** | [Omaha (Douglas County)](https://www.douglascountyfoodinspections.com/) | Loaded | A. Use the letter. The "Score" column is how well the address matched the map, not an inspection score. |
|  | [Rest of the state except Lincoln](https://nda.nebraska.gov/records) | Ask | Its terms forbid bots and republishing without written permission. |
|  | [Lincoln](https://lincoln.ne.gov/City/Departments/Health-Department/Environmental/Food-Safety/) | Ask | Blocks scripts |
| **Nevada** | Las Vegas | Loaded | A |
|  | [Reno (Washoe County)](https://www.nnph.org/resources/food-inspections.php) | Ask | Accela. Ask for the data behind its Washoe Eats app. |
|  | [Carson City](https://www.carsoncity.gov/Home/Components/ServiceDirectory/ServiceDirectory/164/7246) | Ask | Blocks scripts |
| **New Hampshire** | [Whole state except the cities that inspect for themselves](https://dhhs.nh.gov/programs-services/environmental-health-and-you/food-protection/learn-about-food-inspections-view) | Ask | Blocks scripts |
|  | [Manchester](https://www.manchesternh.gov/Departments/Health/Inspections) | Request | Reports on request, through the City Clerk. |
|  | [Nashua](https://inspections.myhealthdepartment.com/nashua-nh) | Ask | MyHealthDepartment |
| **New Jersey** | [Monmouth County](https://mcapps.co.monmouth.nj.us/HealthDept/RestaurantInspection.aspx) | Loaded | H. One search per town, then a PDF whose answers are in form fields, in three layouts. Each place's latest inspection only. |
|  | [Camden County](https://camden-nj.healthinspections.us/camden/) | Reader written, downloading | F |
|  | [Newark and Jersey City](https://www.jerseycitynj.gov/cityhall/Clerk/oprarequests) | Request | Newark blocks scripts; nothing found for Jersey City. 7 business days. |
| **New Mexico** | Albuquerque | Loaded | The live site |
|  | [Rio Rancho, Santa Fe, Las Cruces and the rest of the state](https://www.env.nm.gov/public-record-request/) | Request | One request covers all three. Ask for a spreadsheet, repeated monthly. |
| **New York** | New York City, and the state data set for most other counties | Loaded | A |
|  | [Buffalo (Erie County)](https://www.healthspace.com/Clients/NewYork/Erie/Erie_Live_Web.nsf) | Ask | HealthSpace |
|  | [Suffolk County](https://www.suffolkcountyny.gov) | Ask | Blocks scripts |
| **North Carolina** | [Whole state, county by county](https://public.cdpehs.com/NCENVPBL/ESTABLISHMENT/ShowESTABLISHMENTTablePage.aspx?ESTTST_CTY=60) | Loaded | E. 77,940 food inspections in 12 months, with scores and letter grades. Buncombe (Asheville), Union, Halifax, Swain and Alexander counties have nothing there. |
| **North Dakota** | [Whole state except cities with their own program](https://fims.doh.nd.gov/Web/Inspection/PublicInspectionSearch.aspx) | Loaded | D. 4,987 inspections in 12 months. The state promises only the two newest reports per place, but a year-old day still listed 26. |
|  | [Fargo](https://fargo-nd.healthinspections.us/fargo/) | Reader written, downloading | F |
| **Ohio** | Cincinnati | Loaded | A |
|  | [Dayton; Youngstown and Greene County](https://inspections.phdmc.org/find/router/restaurant) | Youngstown and Greene County loaded, Dayton downloading | H. Two readers. Dayton asks for 10 seconds between requests, so about 26 hours. Youngstown and Greene share one site. |
|  | [Cleveland, Toledo and most other big counties](https://inspections.myhealthdepartment.com/ccbh) | Ask | MyHealthDepartment. Columbus has open data, but only a current status with no date. |
| **Oklahoma** | [Tulsa](https://ok.healthinspections.us/tulsa/) | Reader written, downloading | F |
|  | [Rest of the state](https://www.phin.state.ok.us/inspections/) | Loaded | H. One search per county, then every place opened: there is no search by date. |
| **Oregon** | [Whole state, including Portland](https://inspections.myhealthdepartment.com/oregon) | Ask | MyHealthDepartment |
| **Pennsylvania** | [Whole state except places with their own program](https://www.pafoodsafety.pa.gov/Web/Inspection/PublicInspectionSearch.aspx) | Loaded | D. 47,448 inspections in 12 months, each In or Out of compliance. |
|  | [Philadelphia; Montgomery County](https://philadelphia-pa.healthinspections.us/philadelphia/) | Montgomery County loaded, Philadelphia downloading | F. Bucks County's site has nothing since March 2026: ask the county where it went. |
|  | Delaware County | Loaded | E |
|  | Pittsburgh | Loaded | A |
| **Rhode Island** | [Whole state](https://ri.healthinspections.us/) | Loaded | H. An open feed, newest first, five places a call. Gives violations but no pass or fail, so none is shown. |
| **South Carolina** | Whole state | Loaded | A |
| **South Dakota** | Sioux Falls | Loaded | A |
|  | [Rest of the state](https://sddoh.safefoodinspection.com/Inspection/PublicInspectionSearch.aspx) | Loaded | D. 5,147 inspections in 12 months. Scores out of 100, with violations; the state gives no pass or fail. |
| **Tennessee** | [Whole state, including Nashville, Memphis and Knoxville](https://inspections.myhealthdepartment.com/tennessee) | Ask | MyHealthDepartment |
|  | [Nashville](https://nashville.gov/departments/health/services/submit-public-records-request-health) | Request | Backup if the state says no. Needs a Tennessee resident. |
| **Texas** | Austin, McKinney and Beaumont | Loaded | A |
|  | [Harris County (around Houston); Dallas](https://secureweb.hcphtx.org/fspportal/home) | Decide | H. Harris is current and marks closures, but its service sends every owner's phone, email and an ID number: see the choices below. Dallas: skip, its site doesn't answer and its open data stopped in February 2024. |
|  | [San Antonio, Fort Worth, El Paso](https://foodscores.elpasotexas.gov/) | Ask | The first two block scripts; El Paso wants a disclaimer accepted. |
| **Utah** | [Salt Lake County](https://public.cdpehs.com/UTEnvPbl/VW_EST_PUBLIC/ShowVW_EST_PUBLICTablePage.aspx) | Loaded | E. Has a list of closures with closed and reopened dates. |
|  | [Ogden (Weber-Morgan)](https://www.inspectionsonline.us/ut/weberogden/inspect.nsf/Search?OpenForm) | Reader written, downloading | G |
|  | [Provo; Davis County](https://inspections.myhealthdepartment.com/utah-utahcounty) | Ask | MyHealthDepartment; Accela. |
| **Vermont** | [Whole state](https://vtdoh.safefoodinspection.com/Inspection/PublicInspectionSearch.aspx) | Loaded | D. 3,563 inspections in 12 months. Scores out of 100; violations only in PDF reports. |
| **Virginia** | Fairfax County | Loaded | A |
|  | [Rest of the state](https://inspections.myhealthdepartment.com/virginia) | Ask | MyHealthDepartment. Ask the state for its file. |
| **Washington** | Seattle (King County) | Loaded | A |
|  | [Everett (Snohomish County)](https://snohomishonline.envisionconnect.com/#/pa1/search) | Loaded | H. Its search shows 50 places at most, so it is split by zip and name. Ventura County CA uses the same software. |
|  | [Tacoma; Spokane](https://aca-prod.accela.com/TPCHD/GeneralProperty/PropertyLookUp.aspx?isFoodFacility=Y&TabName=APO) | Ask | Tacoma is on Accela. Spokane posts one PDF, but its server tells bots to stay out. |
| **West Virginia** | [Charleston, Huntington and Morgantown](https://kchd.wv.gov/environmental/Food/Pages/default.aspx) | Ask | MyHealthDepartment. If it says no, anyone may file a request; 5 business days. |
| **Wisconsin** | [Madison (Dane County)](https://publichealthmdc.com/HealthInspections/) | Loaded | H. Searching "%" lists every place; then open each. |
|  | [Milwaukee, Waukesha, Racine](https://www.healthspace.com/Clients/WI/Milwaukee/Web.nsf/home.xsp) | Ask | HealthSpace |
|  | [Rest of the state](https://inspections.myhealthdepartment.com/wisconsin-datcp) | Ask | MyHealthDepartment |
| **Wyoming** | [Whole state except Cheyenne and Casper](https://wda.safefoodinspection.com/Inspection/PublicInspectionSearch.aspx) | Loaded | D. 4,122 inspections in 12 months. Marks each inspection In or Out of compliance. |
|  | [Cheyenne](https://www.laramiecountywy.gov/Resident-Services/Community-Safety-Justice/Inspections-Restaurant-Pool-Daycare) | Ask | Its county page tells bots to stay out. |

## What only David can do

Nothing here has been sent. Each needs your yes, and most need your name on it.

| # | Who | What it opens | Rule to know |
|---|---|---|---|
| 1 | MyHealthDepartment, the vendor | Tennessee, Virginia, Oregon, Hawaii, Wisconsin, much of Ohio, Colorado, West Virginia, Orange County CA, Fort Worth's county | Ask the vendor once, then the agencies it names |
| 2 | Georgia Public Health; Louisiana Health | 9.7M people | Their site gives five places at a time, about 45,000 requests for Georgia. A weekly file would do |
| 3 | Virginia Health | 5.8M | It appears to give files on request. A formal request is limited to Virginia residents and media there |
| 4 | Tennessee Health | 5.1M | Formal requests are for Tennessee residents. Asking for a file is still open to anyone |
| 5 | Oregon Health Authority | 3.1M | Anyone may ask. They acknowledge in 5 business days, finish or explain in 10 more |
| 6 | Kansas Agriculture | 1.6M | Anyone may ask. They must act by the end of the third business day |
| 7 | Hawaii Health | 1.0M | 10 business days. Whether out-of-state people may ask was not confirmed |
| 8 | Alaska DEC, and Anchorage separately | 0.4M | State agencies answer by the 10th working day |
| 9 | Minnesota Health, Hennepin County | 1.4M | Anyone may ask; no fixed deadline |
| 10 | New Mexico Environment Department | 0.3M, with Rio Rancho | Anyone may ask; 15 calendar days. The request must carry a name, address and phone number. See [ipra.md](ipra.md) |
| 11 | HealthSpace, for Milwaukee, Waukesha, Racine, Buffalo and Lake County OH | 2.2M | One vendor, five agencies |
| 12 | Denver, Boise, Reno, Tacoma | 2.8M | All on Accela. Ask each for an export |
| 13 | Boston; Maine CDC; New Hampshire Health | 2.1M | One each. Boston and Maine already publish, so ask only for a way to read it |
| 14 | Nebraska Agriculture | 0.4M, all but Omaha and Lincoln | Its site's terms ask for written permission to read it by script and to republish |
| 15 | Porter County, Indiana | 0.2M | in.gov allows personal use only, except as the public records law allows. Ask for written permission, or make a records request |
| 16 | Connecticut, Massachusetts and New Jersey cities | not counted | Nothing online. One records request per city |

**Choices that decide how far this goes:**

- **Data with no page per inspection.** Most open data gives a row, not a document, and today's rule wants a
  document. Omaha links a PDF for each inspection, so it already fits. This is decision 2 in [expansion-plan.md](expansion-plan.md#decisions-for-david).
- **Iowa's terms.** Its `robots.txt` allows visits but says using the site means accepting its content rules. Someone
  has to decide whether republishing fits them.
- **Harris County, around Houston.** Its public search works for scripts and has no terms against it, but every answer
  carries the owner's name, phone, email and an identification number the public page doesn't show. We would keep none
  of it, yet we would be receiving it about 9,000 times. Either read it and drop those fields on arrival, or tell the
  county about the leak first and wait. Telling them first is the safer choice.
- **Sites that refuse AI crawlers by name.** Eight of those checked on 2026-12-24 allow bots but list Claude's crawler
  among the ones to stay out: the six in the last row above, Williamson County TX and Tulare County CA. Our script
  isn't that crawler and trains nothing, but Claude writes and runs it. None of the 53 servers of loaded sources asked that
  day do this. Until David decides, we leave such sites alone.
- **Disclaimers.** El Paso TX and Jefferson County CO want a visitor to click "accept" first. A person may; a script
  should not.

**More county and city sites, checked 2026-12-24:**

| Site | People | Finding |
|---|---|---|
| Brazos County, Texas | 249,000 | Readable: a list, histories, and a PDF per inspection. Reader written, downloading |
| Pearland, Texas | 130,000 | Latest letter only, nothing newer than September, and one request a minute allowed. Not worth it |
| Williamson County, Texas | 753,000 | Its data is on Quickbase, whose `robots.txt` names and refuses Claude's crawler but allows others. David's choice |
| Tulare County, California | 485,000 | The same: its `robots.txt` refuses AI crawlers by name. David's choice |
| San Mateo County, California | 744,000 | `robots.txt` allows it. A Salesforce page whose data we couldn't read yet; much work |
| Washoe County (Reno), Nevada | 509,000 | Reports are attachments on Accela |
| Kent County, Michigan | 675,000 | Its security certificate leads to a root this Mac doesn't trust, so nothing was read |
| Ottawa County, Michigan | 308,000 | A list of places without inspections; the reports' viewer answered with an error |
| Jefferson County, Colorado | 580,000 | Uses reCAPTCHA. Ask |
| Stanislaus County, California | 558,000 | The server drops our connection. Ask |
| Solano County, California | 455,000 | Its lookup finds nothing, and the county's own site tells bots to stay out. Ask |
| Davis County, Utah | 381,000 | Using the page means accepting its terms. Ask |
| Sonoma County, California | 486,000 | Readable: typed reports with a green, yellow or red placard. Reader written, downloading |
| Erie County, Pennsylvania | 266,000 | Bots allowed, but both its searches answer "An error occurred while trying to retrieve data". Try again in January |
| Pasadena, California | 136,000 | No `robots.txt`, but its page asks search engines not to list it. Not tried further |
| El Dorado County, California | 192,000 | The server refuses scripts. Ask |
| Gloucester County, New Jersey | 313,000 | Its first page is a browser check. Ask |
| Lexington, Kentucky | in the state | Already loaded, from the state's site |
| Floyd County, Indiana | 82,000 | in.gov allows personal use only, as for Porter County |
| DuPage County IL, Hamilton County IN, Yakima WA, Longview and Sugar Land TX, Needham MA | 1.8M together | `robots.txt` refuses AI crawlers by name, among them Claude's, and allows others. Not opened |

## Rules for every target

1. Read `robots.txt` and the terms first. A no means ask. Never get round a CAPTCHA, a block or a sign-in.
2. Save a sample, then write down what every result word means before any page shows it.
3. **A failed inspection is not a closure.** Say closed only where the agency says closed.
4. Drop owners' names, phone numbers, emails and inspectors on arrival. Nebraska's reports print the operator's phone
   and email, and Pennsylvania's list shows phone numbers.
5. Go slowly: one request at a time, only what changed since the last visit.
6. Compare the count with the source's own total before calling a place loaded. Follow
   [Add an agency](agencies.md#add-an-agency).

## How sure this is

- **Opened and answering on 2026-12-22:** every row marked Build, except Bucks County. That means the list or search
  answered, not that a full load was tried. Loading always turns up surprises:
  step 1 found list pages that always fail, a search that drops inspections, and one license number shared by many
  places. So check a few places by a second route, not only the total.
- **Not proven:** the plain-request version of method D, the Export buttons in D and E, how long a full year takes for
  any of them, and Tyler searches outside Tulsa.
- **Rows marked Ask** rest on the site's bot rules, a block, or an official page that links to the vendor. We made no
  requests to MyHealthDepartment.
- **"Nothing online" is a weak claim.** It means a search and the agency's own pages turned up nothing.
- **Records rules** come from the state's law or agency page, except Tennessee, which is from a summary. Check them
  before filing.
- **The new finds are in [inspection-sources.csv](inspection-sources.csv).** Its wave column still follows the older
  order; where they differ, go by this page.
