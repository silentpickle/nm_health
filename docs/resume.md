# Picking up the downloads

Everything was stopped on purpose on 2026-12-24 at about 1:10 pm, because the Mac was shut down. Every saved file was
checked and is whole. Delete this page, and `scripts/resume_downloads.sh`, once all of these are loaded.

## Start again

```bash
scripts/resume_downloads.sh
```

It goes on where each download stopped, one request at a time per server, and keeps logs in
`data/agencies/.work/logs/`. It can be stopped and started again at any time. It won't start by itself after a restart.

| Server | Agencies, in this order | Saved so far |
|---|---|---|
| healthinspections.us | Tulsa, Camden, Fargo, Washington DC, Philadelphia | Tulsa 5,837 files, DC 2,453, Philadelphia 4,737; the others not begun |
| inspectionsonline.us | Kansas City, Clay County, Ogden, then Montana's four | Kansas City 5,326 files, Clay 213, Ogden 474 |
| Phoenix | Maricopa County | 18,002 files |
| San Bernardino County | | 13,637 files |
| Dayton | | 4,684 files; reports set aside before today's fix are asked for again |
| Ventura County | | 1,773 files, still finding places |
| Brazos County | | 639 files |
| Sonoma County | | 52 files, the list only. Its document numbers change, so a new day lists again |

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
