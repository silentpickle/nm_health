# Picking up the downloads

The downloads were started again on 2026-12-26 at 2:09 pm.
Delete this page, and `scripts/resume_downloads.sh`, once all of these are loaded.

## Start again

```bash
scripts/resume_downloads.sh
```

It goes on where each download stopped, one request at a time per server, and keeps logs in
`data/agencies/.work/logs/`. It can be stopped and started again at any time. It won't start by itself after a restart.

| Server | Agencies, in this order | Saved by then |
|---|---|---|
| healthinspections.us | Philadelphia | 6,693 files |
| Phoenix | Maricopa County | 35,450 files |

## When one finishes

Load it, look for words it says it left out, compare with the source, back it up
([backups.md](backups.md)), and update [plan.md](plan.md), [attack-plan.md](attack-plan.md) and
[agencies.md](agencies.md). Besides that:

- **Philadelphia:** the notes about closing were read on 2026-12-26 for the 6,700 files saved by then: only notes, no
  result to show. Look at what came after, and at cart names that are only a person's.
- **Phoenix:** on 2026-12-26, 14 places (7 suspended) matched the county's pages. Compare a few of the newest, and count the reports that describe none of the violations they
  count (`-silent-` in the file name; 2 so far).
- **San Bernardino** is loaded. 146 of 18,815 inspections show their result but not their violations, and 76 say the county
  posted a blank report. The next download reads or drops about 80 of the 146: their forms are known now.
- **Brazos** is loaded. 16 of 2,035 reports show "couldn't be read": the county's own form lacks items its score counts. 65
  print "PS" for a score; ask the county what it means.
- **Sonoma** is loaded. 46 of 4,913 inspections show their result but not their violations. Look at whether a report ever
  ticks "Permit suspension; facility closure required" without a red placard. Its short form can leave the result empty
  and tell of a closure only in a comment (Pho Sonoma, 2026-09-28).

## Also kept

`data/agencies/.work/` holds the checking scripts and `told.tsv`, the closures told only in notes, for step 16.
The local branch `accela-reader-waits` holds the reader for San Joaquin and Tacoma, which waits for David.
