# Copyright (c) 2026 nm_health contributors
"""Settings from config.toml at the repository root (no secrets live there)."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.toml"
DEFAULT_SITE_NAME = "Food Inspection History"
DEFAULT_REPORT_ERROR_URL = "https://github.com/silentpickle/nm_health/issues"
DEFAULT_WINDOW_DAYS = 365
DEFAULT_STRIP_WEEKS = 52
DAYS_PER_WEEK = 7
DEFAULT_FEED_LOOKBACK_DAYS = 2200
DEFAULT_SPOTCHECK_PLACES = 6
DEFAULT_LONG_CLOSURE_DAYS = 14
DEFAULT_JUDGE_TIMEOUT_SECONDS = 240
DEFAULT_AGENCIES_USER_AGENT = "inspection-archiver/1.0"
DEFAULT_AGENCIES_PAUSE = 0.5
DEFAULT_AGENCIES_PORT = 8795
DEFAULT_AGENCIES_QUIET_DAYS = 30
DEFAULT_AGENCIES_CLOSURE_FRESH_DAYS = 14
DEFAULT_AGENCIES_UPDATE_HOURS = 20
DEFAULT_AGENCIES_UPDATE_SERVERS = 8
DEFAULT_AGENCIES_LEAST_SHARE = 0.7


class SettingsError(ValueError):
    """A setting in config.toml is out of its allowed range."""


@dataclass(frozen=True)
class Settings:
    """Every setting the collector, ingest and site build read."""

    report_url: str
    user_agent: str
    timeout_seconds: int
    archive_dir: Path
    manifest: Path
    db: Path
    site_dir: Path
    cdx_url: str
    raw_url_template: str
    pdf_base_url: str
    site_name: str = DEFAULT_SITE_NAME
    indexable: bool = False
    # Where the About page's "Report an error" link goes.
    report_error_url: str = DEFAULT_REPORT_ERROR_URL
    # Only inspections this recent are collected and shown (archived PDFs are kept regardless).
    window_days: int = DEFAULT_WINDOW_DAYS
    # Weeks each place's tick strip covers, one tick per week, newest on the right: 1 to window_days // 7.
    strip_weeks: int = DEFAULT_STRIP_WEEKS
    feed_url: str = ""
    feed_categories: str = ""
    feed_bounds: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)  # lat1, lat2, lng1, lng2
    # Feed records are filtered by creation date, which can precede the inspection by years.
    feed_lookback_days: int = DEFAULT_FEED_LOOKBACK_DAYS
    feed_raw_dir: Path = ROOT / "data" / "feed" / "raw"
    # Places sampled into an LLM spot-check packet (nm-health spotcheck).
    spotcheck_places: int = DEFAULT_SPOTCHECK_PLACES
    # A closure with no reopening on record this long is listed for a second opinion (audit, nm-health judge).
    long_closure_days: int = DEFAULT_LONG_CLOSURE_DAYS
    judge_command: str = "agy"
    judge_timeout_seconds: int = DEFAULT_JUDGE_TIMEOUT_SECONDS
    judge_cache: Path = ROOT / "data" / "judgements.json"
    # Other agencies' inspections (nm-health agencies): their saved originals, and the database every agency shares.
    agencies_raw_dir: Path = ROOT / "data" / "agencies"
    agencies_db: Path = ROOT / "data" / "inspections.db"
    agencies_user_agent: str = DEFAULT_AGENCIES_USER_AGENT
    agencies_pause: float = DEFAULT_AGENCIES_PAUSE
    agencies_port: int = DEFAULT_AGENCIES_PORT
    # An agency's newest inspection older than this when we ask means its data has stopped moving.
    agencies_quiet_days: int = DEFAULT_AGENCIES_QUIET_DAYS
    # A closure with nothing after it is greyed in lists once it is older than this.
    agencies_closure_fresh_days: int = DEFAULT_AGENCIES_CLOSURE_FRESH_DAYS
    # The 200 biggest metros and every source found: what the pages say of cities we don't have.
    agencies_metros: Path = ROOT / "docs" / "coverage-200-metros.csv"
    agencies_sources: Path = ROOT / "docs" / "inspection-sources.csv"
    # What `nm-health agencies update` passes over, how many servers it asks at once, and the least a load may leave.
    agencies_update_hours: int = DEFAULT_AGENCIES_UPDATE_HOURS
    agencies_slow_hours: tuple[
        tuple[str, int], ...
    ] = ()  # agency id and its own hours, where asking takes most of a day
    agencies_update_servers: int = DEFAULT_AGENCIES_UPDATE_SERVERS
    agencies_least_share: float = DEFAULT_AGENCIES_LEAST_SHARE
    # The R2 bucket that keeps a copy of every download (nm-health agencies backup).
    agencies_bucket: str = ""
    # News write-ups of the weekly reports (docs/news-links.md): one JSON line per article, and the sites allowed.
    news_links: Path = ROOT / "data" / "news" / "links.jsonl"
    news_hosts: tuple[str, ...] = ()
    # Each news site's name as readers know it, by domain: (("abqjournal.com", "Albuquerque Journal"),).
    news_outlets: tuple[tuple[str, str], ...] = ()
    # A capture's page on the Internet Archive, for people: {timestamp}, {url}.
    snapshot_url_template: str = "https://web.archive.org/web/{timestamp}/{url}"
    # Reports the last site build could not read, one "file: why" per line (site.yml fails the run when not empty).
    unreadable_list: Path = ROOT / "data" / "unreadable_reports.txt"

    def __post_init__(self) -> None:
        """Reject a strip longer than the data kept, or empty."""
        most = self.window_days // DAYS_PER_WEEK
        if not 1 <= self.strip_weeks <= most:
            message = f"[site] strip_weeks is {self.strip_weeks}; it must be 1 to {most} (window_days // 7)"
            raise SettingsError(message)


def load(path: Path = CONFIG_PATH) -> Settings:
    """Read config.toml; relative paths in it are relative to the file's own folder."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.resolve().parent
    source, paths, wayback, site, feed = data["source"], data["paths"], data["wayback"], data["site"], data["feed"]
    return Settings(
        report_url=str(source["report_url"]),
        user_agent=str(source["user_agent"]),
        timeout_seconds=int(source["timeout_seconds"]),
        archive_dir=base / str(paths["archive_dir"]),
        manifest=base / str(paths["manifest"]),
        db=base / str(paths["db"]),
        site_dir=base / str(paths["site_dir"]),
        unreadable_list=base / str(paths["unreadable_list"]),
        cdx_url=str(wayback["cdx_url"]),
        raw_url_template=str(wayback["raw_url_template"]),
        pdf_base_url=str(site["pdf_base_url"]),
        site_name=str(site["name"]),
        indexable=bool(site["indexable"]),
        report_error_url=str(site["report_error_url"]),
        window_days=int(site["window_days"]),
        strip_weeks=int(site.get("strip_weeks", DEFAULT_STRIP_WEEKS)),
        feed_url=str(feed["details_url"]),
        feed_categories=str(feed["categories"]),
        feed_bounds=(
            float(feed["lat1"]),
            float(feed["lat2"]),
            float(feed["lng1"]),
            float(feed["lng2"]),
        ),
        feed_lookback_days=int(feed["lookback_days"]),
        feed_raw_dir=base / str(feed["raw_dir"]),
        spotcheck_places=int(data.get("spotcheck", {}).get("places", DEFAULT_SPOTCHECK_PLACES)),
        long_closure_days=int(data.get("audit", {}).get("long_closure_days", DEFAULT_LONG_CLOSURE_DAYS)),
        judge_command=str(data.get("judge", {}).get("command", "agy")),
        judge_timeout_seconds=int(data.get("judge", {}).get("timeout_seconds", DEFAULT_JUDGE_TIMEOUT_SECONDS)),
        judge_cache=base / str(data.get("judge", {}).get("cache", "data/judgements.json")),
        agencies_raw_dir=base / str(data.get("agencies", {}).get("raw_dir", "data/agencies")),
        agencies_db=base / str(data.get("agencies", {}).get("db", "data/inspections.db")),
        agencies_user_agent=str(data.get("agencies", {}).get("user_agent", DEFAULT_AGENCIES_USER_AGENT)),
        agencies_pause=float(data.get("agencies", {}).get("pause_seconds", DEFAULT_AGENCIES_PAUSE)),
        agencies_port=int(data.get("agencies", {}).get("port", DEFAULT_AGENCIES_PORT)),
        agencies_quiet_days=int(data.get("agencies", {}).get("quiet_days", DEFAULT_AGENCIES_QUIET_DAYS)),
        agencies_closure_fresh_days=int(
            data.get("agencies", {}).get("closure_fresh_days", DEFAULT_AGENCIES_CLOSURE_FRESH_DAYS)
        ),
        agencies_metros=base / str(data.get("agencies", {}).get("metros", "docs/coverage-200-metros.csv")),
        agencies_sources=base / str(data.get("agencies", {}).get("sources", "docs/inspection-sources.csv")),
        agencies_update_hours=int(data.get("agencies", {}).get("update_hours", DEFAULT_AGENCIES_UPDATE_HOURS)),
        agencies_slow_hours=tuple(
            (agency, int(hours)) for agency, hours in data.get("agencies", {}).get("slow_hours", {}).items()
        ),
        agencies_update_servers=int(data.get("agencies", {}).get("update_servers", DEFAULT_AGENCIES_UPDATE_SERVERS)),
        agencies_least_share=float(data.get("agencies", {}).get("least_share", DEFAULT_AGENCIES_LEAST_SHARE)),
        agencies_bucket=str(data.get("agencies", {}).get("bucket", "")),
        news_links=base / str(data.get("news", {}).get("links", "data/news/links.jsonl")),
        news_hosts=tuple(str(host).lower() for host in data.get("news", {}).get("hosts", [])),
        news_outlets=tuple((str(k), str(v)) for k, v in data.get("news", {}).get("outlets", {}).items()),
        snapshot_url_template=str(wayback.get("snapshot_url_template", Settings.snapshot_url_template)),
    )
