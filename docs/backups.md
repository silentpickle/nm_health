# Backups of other agencies' downloads

The downloads in `data/agencies/` are not in Git. Copies go to a private Cloudflare R2 bucket, `nm-health-archive`,
created 2026-12-23. Why it works this way: [DESIGN.md](DESIGN.md#downloads-are-backed-up-outside-git).

```bash
uv run --env-file secrets.env nm-health agencies backup             # every finished download not copied yet
uv run --env-file secrets.env nm-health agencies restore chicago    # bring one back; its folder must not be there
```

Files are named `agencies/<agency>/<time of download>.tar`. A download still running is left out.

First backup, 2026-12-23: 46 agencies, 182 MB. Vermont's was restored to another folder and came back the same, byte for
byte. The key was refused when it tried to change a file, delete one, or open another project's bucket.

## The key (once)

1. In Cloudflare, open **R2**, then **Manage** next to **API Tokens**, then **Create Account API token**.
2. Name it `nm-health-archive`. Permission: **Object Read & Write**. Under buckets choose **Apply to specific buckets
   only** and pick `nm-health-archive`.
3. Put the account ID, Access Key ID and Secret Access Key in `secrets.env` as `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID` and
   `R2_SECRET_ACCESS_KEY`. Cloudflare shows the secret once.

This key can't see other buckets, and can't take the lock off.

## Other projects in the same account

- Each project gets its own bucket, named after the project: `<project>-<what it holds>`.
- Each project gets its own key, limited to its own bucket. Never a key for all buckets.
- Lock a bucket if it holds originals that must not change. Leave the lock off for files a site rewrites.

Another project already had a bucket in this account. Nothing here touches it.

## Deleting something on purpose

The lock has no end date. To delete, open the bucket's settings in Cloudflare, remove the rule `keep-everything`, delete
the file, and put the rule back: no prefix, kept indefinitely.

## How fast it grows

A backup of every agency is about 1 GB (measured 2026-12-30), and nothing in the bucket can be deleted. Weekly backups add
about 50 GB a year, under $1 a month by the end of it. Daily ones would add 365 GB, about $6.50 a month and growing. So
back up weekly, and after any first download.
