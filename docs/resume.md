# Picking up the download

Philadelphia is the only one left. It was started again on 2026-12-26 at 2:16 pm.
Delete this page, and `scripts/resume_downloads.sh`, once it is loaded.

## Start again

```bash
scripts/resume_downloads.sh
```

It goes on where the download stopped, one request at a time per server, and keeps logs in
`data/agencies/.work/logs/`. It can be stopped and started again at any time. It won't start by itself after a restart.

| Server | Agencies, in this order | Saved by then |
|---|---|---|
| healthinspections.us | Philadelphia | 9,918 files (6:40 pm) |

## When it finishes

Load it, look for words it says it left out, compare with the source, back it up
([backups.md](backups.md)), and update [plan.md](plan.md), [attack-plan.md](attack-plan.md) and
[agencies.md](agencies.md). Besides that:

- **Philadelphia:** the notes about closing were read on 2026-12-26 for the 6,700 files saved by then: only notes, no
  result to show. Look at what came after, and at cart names that are only a person's.
- **Phoenix** is loaded. 28 places compared with the county's pages matched. Of 40 more, one lacked an inspection posted
  after we looked (each permit is asked once a month). 2 reports describe none of the violations they count, and the
  county couldn't show 5; the next download asks for those again.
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
