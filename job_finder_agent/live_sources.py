"""Live job discovery through aggregator channels.

Two channels feed board coverage (LinkedIn, Indeed, Glassdoor, ...) without ever
touching the user's own LinkedIn account:

- JSearch (RapidAPI): a licensed API that reads Google for Jobs. No scraping on our side.
- JobSpy: open-source library that reads logged-out public job search pages. It is
  run at low volume with pauses, and never with credentials.

Every fetch is written to a snapshot file so ranking can be re-run and tuned
without spending API quota or re-hitting the boards.
"""
from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from .geo import nearest_town, zip_coordinates
from .models import JobPosting
from .user_config import load_secret, search_config_path, writable_search_config_path
from .sources import BaseJobSource, _infer_seniority, extract_skills, merge_duplicate_postings

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SNAPSHOT_DIR = PROJECT_ROOT / "source_feeds" / "live"

JSEARCH_HOST = "jsearch.p.rapidapi.com"
JSEARCH_KEY_ENV_VARS = ("JSEARCH_API_KEY", "RAPIDAPI_KEY")

KNOWN_BOARDS = {
    "linkedin": "linkedin",
    "indeed": "indeed",
    "glassdoor": "glassdoor",
    "ziprecruiter": "ziprecruiter",
    "monster": "monster",
    "dice": "dice",
    "builtin": "builtin",
    "built in": "builtin",
    "greenhouse": "greenhouse",
    "lever": "lever",
}

HOURS_PER_YEAR = 2080
ANNUAL_MULTIPLIERS = {"year": 1, "yearly": 1, "month": 12, "monthly": 12, "week": 52, "weekly": 52, "day": 260, "daily": 260, "hour": HOURS_PER_YEAR, "hourly": HOURS_PER_YEAR}


@dataclass
class SearchQuery:
    query: str
    remote: bool = False


RADIUS_CHOICES = tuple(range(10, 101, 10))


@dataclass
class SearchConfig:
    location: str = ""
    radius_miles: int = 50
    home_zip: str | None = None
    date_posted: str = "week"
    queries: list[SearchQuery] = field(default_factory=list)
    jsearch: dict[str, Any] = field(default_factory=dict)
    jobspy: dict[str, Any] = field(default_factory=dict)


@dataclass
class LiveFetchResult:
    jobs: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    snapshot_path: Path | None = None


def load_search_config(path: str | Path | None = None) -> SearchConfig:
    raw = json.loads(Path(path or search_config_path()).read_text(encoding="utf-8"))
    return SearchConfig(
        location=raw.get("location", ""),
        radius_miles=int(raw.get("radius_miles", 50)),
        home_zip=raw.get("home_zip"),
        date_posted=raw.get("date_posted", "week"),
        queries=[SearchQuery(query=item["query"], remote=bool(item.get("remote"))) for item in raw.get("queries", [])],
        jsearch=raw.get("jsearch", {}),
        jobspy=raw.get("jobspy", {}),
    )


def save_search_area(zip_code: str, radius_miles: int, path: str | Path | None = None) -> dict[str, Any]:
    """Set home ZIP + radius; the search location becomes the nearest town to that ZIP."""
    if radius_miles not in RADIUS_CHOICES:
        raise ValueError(f"Radius must be one of {', '.join(map(str, RADIUS_CHOICES))} miles")
    coords = zip_coordinates(zip_code)
    if not coords:
        raise ValueError(f"Unknown ZIP code: {zip_code}")
    config_path = Path(path) if path else writable_search_config_path()
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    raw["home_zip"] = zip_code
    raw["radius_miles"] = radius_miles
    raw["location"] = nearest_town(coords)
    config_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    return {"home_zip": zip_code, "radius_miles": radius_miles, "location": raw["location"]}


def _clean(value: Any) -> Any:
    """Turn pandas NaN/None/blank into None."""
    if value is None:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return value


def annual_salary(min_amount: Any, max_amount: Any, period: Any = "year") -> int | None:
    """Midpoint of the posted range, converted to an annual figure."""
    low, high = _clean(min_amount), _clean(max_amount)
    amounts = [float(value) for value in (low, high) if value is not None]
    if not amounts:
        return None
    multiplier = ANNUAL_MULTIPLIERS.get(str(_clean(period) or "year").strip().lower(), 1)
    return int(round(sum(amounts) / len(amounts) * multiplier))


def board_slug(publisher: Any, fallback: str) -> str:
    text = str(_clean(publisher) or "").strip().lower()
    for marker, slug in KNOWN_BOARDS.items():
        if marker in text:
            return slug
    return fallback


def _search_place(query: SearchQuery, config: SearchConfig) -> str:
    return "Remote" if query.remote else config.location


# ---------------------------------------------------------------------------
# JSearch
# ---------------------------------------------------------------------------

class QuotaLedger:
    """Counts JSearch requests per calendar month so the free tier is never overrun."""

    def __init__(self, path: Path, monthly_budget: int):
        self.path = path
        self.monthly_budget = monthly_budget

    def _month(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m")

    def _load(self) -> dict[str, int]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def used(self) -> int:
        return int(self._load().get(self._month(), 0))

    def remaining(self) -> int:
        return max(0, self.monthly_budget - self.used())

    def record(self, count: int = 1) -> None:
        data = self._load()
        month = self._month()
        data[month] = int(data.get(month, 0)) + count
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _http_get_json(url: str, headers: dict[str, str], timeout: int = 30) -> dict[str, Any]:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def jsearch_record_to_posting(raw: dict[str, Any]) -> JobPosting:
    title = str(_clean(raw.get("job_title")) or "").strip()
    description = str(_clean(raw.get("job_description")) or "")
    remote = bool(raw.get("job_is_remote"))
    city, state = _clean(raw.get("job_city")), _clean(raw.get("job_state"))
    place = _clean(raw.get("job_location")) or ", ".join(part for part in (city, state) if part)
    location = "Remote" if remote else str(place or "")

    direct = next((option for option in raw.get("apply_options") or [] if option.get("is_direct") and option.get("apply_link")), None)
    url = (direct or {}).get("apply_link") or _clean(raw.get("job_apply_link")) or _clean(raw.get("job_google_link"))

    highlights = raw.get("job_highlights") or {}
    highlight_text = " ".join(" ".join(items) for items in highlights.values() if isinstance(items, list))

    return JobPosting(
        title=title,
        company=str(_clean(raw.get("employer_name")) or "Unknown").strip(),
        location=location,
        remote=remote,
        salary=annual_salary(raw.get("job_min_salary"), raw.get("job_max_salary"), raw.get("job_salary_period")),
        seniority=_infer_seniority(title),
        skills=extract_skills(f"{title} {description} {highlight_text}"),
        description=description,
        source=board_slug(raw.get("job_publisher"), "jsearch"),
        url=str(url).strip() if url else None,
        via="jsearch",
    )


class JSearchSource(BaseJobSource):
    def __init__(
        self,
        queries: list[SearchQuery],
        config: SearchConfig,
        api_key: str | None = None,
        ledger: QuotaLedger | None = None,
        http_get: Callable[[str, dict[str, str]], dict[str, Any]] = _http_get_json,
    ):
        self.queries = queries
        self.config = config
        self.options = config.jsearch
        self.api_key = (
            api_key
            or next((os.environ[name] for name in JSEARCH_KEY_ENV_VARS if os.environ.get(name)), None)
            or load_secret("jsearch_api_key")
        )
        self.ledger = ledger or QuotaLedger(DEFAULT_SNAPSHOT_DIR / "jsearch_usage.json", int(self.options.get("monthly_request_budget", 100)))
        self.http_get = http_get
        self.warnings: list[str] = []

    def _url(self, query: SearchQuery) -> str:
        text = query.query if query.remote else f"{query.query} in {self.config.location}"
        params = {
            "query": text,
            "page": 1,
            "num_pages": 1,
            "country": self.options.get("country", "us"),
            "date_posted": self.config.date_posted,
        }
        if query.remote:
            params["work_from_home"] = "true"
        else:
            params["radius"] = round(self.config.radius_miles * 1.609)  # JSearch takes km
        return f"https://{JSEARCH_HOST}/search?{urllib.parse.urlencode(params)}"

    def fetch_jobs(self) -> list[JobPosting]:
        if not self.api_key:
            self.warnings.append("JSearch skipped: add your RapidAPI key in Settings (or set JSEARCH_API_KEY) to enable it.")
            return []
        headers = {"X-RapidAPI-Key": self.api_key, "X-RapidAPI-Host": JSEARCH_HOST}
        jobs: list[JobPosting] = []
        for query in self.queries:
            if self.ledger.remaining() <= 0:
                self.warnings.append(
                    f"JSearch monthly budget of {self.ledger.monthly_budget} requests reached; skipped remaining queries."
                )
                break
            try:
                payload = self.http_get(self._url(query), headers)
            except urllib.error.HTTPError as error:
                self.ledger.record()
                self.warnings.append(f"JSearch '{query.query}' failed: HTTP {error.code} {error.reason}")
                if error.code in (401, 403, 429):
                    break
                continue
            except (urllib.error.URLError, TimeoutError, ValueError) as error:
                self.warnings.append(f"JSearch '{query.query}' failed: {error}")
                continue
            self.ledger.record()
            jobs.extend(jsearch_record_to_posting(raw) for raw in payload.get("data") or [])
        return jobs


# ---------------------------------------------------------------------------
# JobSpy
# ---------------------------------------------------------------------------

def jobspy_record_to_posting(raw: dict[str, Any]) -> JobPosting:
    title = str(_clean(raw.get("title")) or "").strip()
    description = str(_clean(raw.get("description")) or "")
    remote = bool(_clean(raw.get("is_remote")))
    location = "Remote" if remote else str(_clean(raw.get("location")) or "")
    declared_skills = [skill.strip() for skill in str(_clean(raw.get("skills")) or "").split(",") if skill.strip()]
    level = _clean(raw.get("job_level"))
    url = _clean(raw.get("job_url_direct")) or _clean(raw.get("job_url"))
    return JobPosting(
        title=title,
        company=str(_clean(raw.get("company")) or "Unknown").strip(),
        location=location,
        remote=remote,
        salary=annual_salary(raw.get("min_amount"), raw.get("max_amount"), raw.get("interval")),
        seniority=_infer_seniority(title, [{"value": level}] if level else []),
        skills=extract_skills(f"{title} {description}", declared_skills),
        description=description,
        source=board_slug(raw.get("site"), "jobspy"),
        url=str(url).strip() if url else None,
        via="jobspy",
    )


def _default_scrape(**kwargs: Any) -> Any:
    from jobspy import scrape_jobs  # optional dependency, imported only when used

    return scrape_jobs(**kwargs)


class JobSpySource(BaseJobSource):
    def __init__(
        self,
        queries: list[SearchQuery],
        config: SearchConfig,
        scrape: Callable[..., Any] = _default_scrape,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.queries = queries
        self.config = config
        self.options = config.jobspy
        self.scrape = scrape
        self.sleep = sleep
        self.warnings: list[str] = []

    def _kwargs(self, query: SearchQuery) -> dict[str, Any]:
        hours_old = int(self.options.get("hours_old") or {"day": 24, "3days": 72, "week": 168, "month": 720}.get(self.config.date_posted, 168))
        kwargs: dict[str, Any] = {
            "site_name": self.options.get("sites", ["linkedin", "indeed"]),
            "search_term": query.query,
            "results_wanted": int(self.options.get("results_per_query", 15)),
            "hours_old": hours_old,
            "country_indeed": "usa",
            "fetch_description": bool(self.options.get("fetch_description", True)),
            "enforce_annual_salary": True,
            "verbose": 0,
        }
        if query.remote:
            kwargs["is_remote"] = True
            kwargs["location"] = "United States"
        else:
            kwargs["location"] = self.config.location
            kwargs["distance"] = self.config.radius_miles
        return kwargs

    def fetch_jobs(self) -> list[JobPosting]:
        jobs: list[JobPosting] = []
        pause = float(self.options.get("pause_seconds", 10))
        for index, query in enumerate(self.queries):
            if index:
                self.sleep(pause)
            try:
                frame = self.scrape(**self._kwargs(query))
            except ImportError:
                self.warnings.append("JobSpy skipped: install it with `pip install python-jobspy`.")
                return jobs
            except Exception as error:  # boards fail in many ways (429s, layout changes); never abort the run
                self.warnings.append(f"JobSpy '{query.query}' failed: {error}")
                continue
            for site, message in (getattr(frame, "attrs", {}) or {}).get("errors", {}).items():
                self.warnings.append(f"JobSpy {site} '{query.query}': {message}")
            records = frame.to_dict("records") if hasattr(frame, "to_dict") else list(frame)
            jobs.extend(jobspy_record_to_posting(raw) for raw in records)
        return jobs


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def save_snapshot(jobs: list[dict[str, Any]], warnings: list[str], directory: Path = DEFAULT_SNAPSHOT_DIR) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = directory / f"jobs_{stamp}.json"
    path.write_text(
        json.dumps({"fetched_at": datetime.now(timezone.utc).isoformat(), "warnings": warnings, "jobs": jobs}, indent=2),
        encoding="utf-8",
    )
    return path


def latest_snapshot(directory: Path = DEFAULT_SNAPSHOT_DIR) -> Path | None:
    snapshots = sorted(directory.glob("jobs_*.json"))
    return snapshots[-1] if snapshots else None


def fetch_live_jobs(
    config: SearchConfig | None = None,
    channels: list[str] | None = None,
    jsearch: JSearchSource | None = None,
    jobspy: JobSpySource | None = None,
    snapshot_dir: Path | None = DEFAULT_SNAPSHOT_DIR,
) -> LiveFetchResult:
    config = config or load_search_config()
    wanted = set(channels or [name for name in ("jsearch", "jobspy") if getattr(config, name).get("enabled", True)])
    postings: list[JobPosting] = []
    warnings: list[str] = []

    if "jsearch" in wanted:
        source = jsearch or JSearchSource(config.queries, config)
        postings.extend(source.fetch_jobs())
        warnings.extend(source.warnings)
    if "jobspy" in wanted:
        source = jobspy or JobSpySource(config.queries, config)
        postings.extend(source.fetch_jobs())
        warnings.extend(source.warnings)

    jobs = merge_duplicate_postings([posting.to_record() for posting in postings if posting.title])
    snapshot_path = save_snapshot(jobs, warnings, snapshot_dir) if snapshot_dir else None
    return LiveFetchResult(jobs=jobs, warnings=warnings, snapshot_path=snapshot_path)
