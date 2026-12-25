# Picking up the downloads

The downloads were started again on 2026-12-25 at 10:51 am.
Delete this page, and `scripts/resume_downloads.sh`, once all of these are loaded.

## Start again

```bash
scripts/resume_downloads.sh
```

It goes on where each download stopped, one request at a time per server, and keeps logs in
`data/agencies/.work/logs/`. It can be stopped and started again at any time. It won't start by itself after a restart.

| Server | Agencies, in this order | Saved by then |
|---|---|---|
| healthinspections.us | Fargo, Washington DC, Philadelphia | Fargo 1,507 files, DC 2,453, Philadelphia 4,737 |
| inspectionsonline.us | Ogden, then Montana's four | Ogden 492 files |
| Phoenix | Maricopa County | 26,149 files |
| San Bernardino County | | 21,131 files |
| Dayton | | 6,938 files |
| Ventura County | | 15,111 files |

## When one finishes

Load it, look for words it says it left out, compare with the source, back it up
([backups.md](backups.md)), and update [plan.md](plan.md), [attack-plan.md](attack-plan.md) and
[agencies.md](agencies.md). Besides that:

- **Montana's four** are already loaded. Load and back them up again only after their new fetch finishes. Their older
  files are in `data/agencies/.work/io-old/` until then.
- **Washington DC:** list comments about suspension or closing that the reader doesn't match, and count its state as loaded.
- **Phoenix:** compare suspensions with a place's page.
- **San Bernardino:** count the reports set aside.
- **Ventura:** its log names places a search could have hidden. Compare its closures with the county's own lists.
- **Brazos** is loaded. 32 of 2,035 reports show "couldn't be read". 65 print "PS" for a score; ask the county what it means.
- **Sonoma** is loaded. 309 of 4,897 inspections show their result but not their violations, mostly because the reader
  finds no end to an inspector's comment. Mend that, raise `READER_VERSION`, and fetch again. Look at more of its 71 red
  placards, and at whether a report ticks "Permit suspension; facility closure required" without one.

## Also kept

`data/agencies/.work/` holds the checking scripts and `told.tsv`, the closures told only in notes, for step 16.
The local branch `accela-reader-waits` holds the reader for San Joaquin and Tacoma, which waits for David.
