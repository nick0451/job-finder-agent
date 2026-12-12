"""JSON bridge for the web dashboard.

The Node server shells out to this module so all ranking stays in the Python engine:

    python -m job_finder_agent.api rank --feed latest --sort score --role-focus systems
    python -m job_finder_agent.api fetch
    python -m job_finder_agent.api snapshots
    python -m job_finder_agent.api decide --key "<title|company|location>" --action approve
    python -m job_finder_agent.api set-area --zip 80202 --radius 50
    python -m job_finder_agent.api get-settings
    python -m job_finder_agent.api save-settings < settings.json

Every command prints one JSON object to stdout.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .cli import build_default_profile, search_area
from .geo import PLACES_FILE, ZCTA_FILE
from .live_sources import (DEFAULT_SNAPSHOT_DIR, RADIUS_CHOICES, fetch_live_jobs, latest_snapshot, load_search_config,
                           save_search_area)
from .models import UserProfile
from .pipeline import ROLE_FAMILIES, build_job_cards, matches_role_family, normalize_jobs, rank_jobs, sort_job_cards
from .scoring import WEIGHTS, core_skill_hits, distance_from_home, location_status, passes_area_filter, passes_pay_floor, passes_skill_gate
from .source_registry import build_default_registry
from .user_config import (load_profile_data, load_secret, profile_is_example, save_profile_data, save_secret,
                          search_config_is_example, writable_search_config_path)

DECISION_LOG_PATH = Path(__file__).resolve().parent.parent / "decision_log.json"
DECISION_LISTS = ("approved", "rejected", "pending", "to_apply", "shortlist")
BREAKDOWN_MAX = dict(WEIGHTS)
SNAPSHOT_NAME = re.compile(r"^jobs_\d{8}_\d{6}\.json$")

ROLE_TARGETS = {
    "identity": ["Identity Engineer", "Microsoft 365 Engineer", "Exchange Engineer"],
    "systems": ["Systems Engineer", "Messaging Engineer", "Exchange Engineer"],
    "m365": ["Microsoft 365 Engineer", "Exchange Engineer", "Identity Engineer"],
    "cloud": ["Cloud Engineer", "Platform Engineer", "Systems Engineer"],
}


def job_key(job: dict[str, Any]) -> str:
    """Same identity the Tk dashboard used, so existing decisions carry over."""
    return "|".join(str(job.get(part) or "").strip().lower() for part in ("title", "company", "location"))


def load_decisions() -> dict[str, Any]:
    try:
        data = json.loads(DECISION_LOG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    decisions: dict[str, Any] = {name: [str(item) for item in data.get(name, [])] for name in DECISION_LISTS}
    decisions["audit"] = [item for item in data.get("audit", []) if isinstance(item, dict)]
    return decisions


def save_decisions(decisions: dict[str, Any]) -> None:
    payload = {name: sorted(set(decisions.get(name, []))) for name in DECISION_LISTS}
    payload["audit"] = decisions.get("audit", [])
    DECISION_LOG_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def review_status(key: str, source: str, decisions: dict[str, Any], approval_sources: set[str]) -> str:
    for name in ("approved", "rejected", "to_apply", "shortlist"):
        if key in decisions[name]:
            return name
    return "pending_approval" if source in approval_sources else "ready"


WORK_TYPES = ("all", "remote", "onsite")


def _is_remote_record(job: dict[str, Any]) -> bool:
    location = str(job.get("location") or "").lower()
    return bool(job.get("remote")) or "remote" in location or "distributed" in location


def profile_from_controls(salary_floor: int | None, seniority: str | None, work_type: str, role_focus: str,
                          min_skills: int | None = None, pay_filter: bool | None = None) -> UserProfile:
    profile = build_default_profile()
    if min_skills is not None:
        profile.min_core_skills = min_skills
    if pay_filter is not None:
        profile.hide_below_floor = pay_filter
    home_label = search_area()[0].lower()
    if salary_floor:
        profile.salary_floor = salary_floor
    profile.seniority = seniority or profile.seniority
    profile.preferred_locations = {"remote": ["remote"], "onsite": [home_label]}.get(work_type, ["remote", home_label])
    if role_focus in ROLE_TARGETS:
        profile.target_roles = ROLE_TARGETS[role_focus]
    return profile


def _demo_jobs() -> list[dict[str, Any]]:
    try:
        from .gui import demo_jobs
    except ImportError:  # tkinter missing; fall back to the CLI sample set
        from .cli import demo_jobs
    return demo_jobs()


def load_feed(feed: str) -> tuple[list[dict[str, Any]], str]:
    if feed == "demo":
        return _demo_jobs(), "Demo feed"
    if feed == "latest":
        path = latest_snapshot()
        if not path:
            return _demo_jobs(), "Demo feed (no live snapshot yet)"
    elif SNAPSHOT_NAME.match(feed):
        path = DEFAULT_SNAPSHOT_DIR / feed
        if not path.exists():
            raise ValueError(f"Snapshot not found: {feed}")
    else:
        raise ValueError(f"Unknown feed: {feed}")
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload.get("jobs", []), path.name


def command_rank(args: argparse.Namespace) -> dict[str, Any]:
    jobs, feed_name = load_feed(args.feed)
    profile = profile_from_controls(args.salary_floor, args.seniority, args.work_type, args.role_focus,
                                    args.min_skills, None if args.pay_filter is None else args.pay_filter == "on")
    total = len(normalize_jobs(jobs))

    if args.work_type == "remote":
        jobs = [job for job in jobs if _is_remote_record(job)]
    elif args.work_type == "onsite":
        jobs = [job for job in jobs if not _is_remote_record(job)]
    after_remote = len(normalize_jobs(jobs))
    jobs = [job for job in jobs if matches_role_family(str(job.get("title") or ""), args.role_focus)]
    after_role = len(normalize_jobs(jobs))
    # Stage the remaining gates (same order as rank_jobs) so each hidden count is explainable.
    postings = [job for job in normalize_jobs(jobs) if passes_area_filter(job, profile)]
    after_area = len(postings)
    postings = [job for job in postings if passes_skill_gate(job, profile)]
    after_skills = len(postings)

    ranked = rank_jobs(jobs, profile)
    cards = sort_job_cards(build_job_cards(ranked), args.sort)

    registry = build_default_registry()
    approval_sources = {source.name for source in registry.enabled_sources() if source.approval_required}
    decisions = load_decisions()

    out_cards = []
    for card in cards:
        detail = card.detail_panel
        record = {"title": card.title, "company": card.company, "location": card.location}
        key = job_key(record)
        posting = next(item.job for item in ranked if item.job.title == card.title and item.job.company == card.company and item.job.location == card.location)
        out_cards.append({
            "key": key,
            "title": card.title,
            "company": card.company,
            "location": card.location,
            "remote": card.remote,
            "salary": card.salary,
            "seniority": card.seniority,
            "source": card.source,
            "via": detail.get("via"),
            "url": detail.get("url"),
            "score": card.score,
            "fit_summary": card.fit_summary,
            "reasons": card.reasons,
            "breakdown": card.breakdown,
            "skills": detail.get("skills") or [],
            "description": detail.get("description") or "",
            "location_status": location_status(posting, profile),
            "core_skill_hits": core_skill_hits(posting, profile),
            "distance_miles": distance_from_home(posting, profile),
            "status": review_status(key, card.source.strip().lower(), decisions, approval_sources),
        })

    return {
        "feed": feed_name,
        "jobs": out_cards,
        "counts": {
            "in_feed": total,
            "hidden_work_type": total - after_remote,
            "hidden_role": after_remote - after_role,
            "hidden_area": after_role - after_area,
            "hidden_skills": after_area - after_skills,
            "hidden_pay": after_skills - len(ranked),
            "shown": len(out_cards),
        },
        "profile": {
            "home": search_area()[0],
            "home_zip": search_area()[3],
            "radius_miles": profile.radius_miles,
            "radius_choices": list(RADIUS_CHOICES),
            "min_core_skills": profile.min_core_skills,
            "core_skills": profile.must_have_skills,
            "pay_filter": profile.hide_below_floor,
            "work_type": args.work_type,
            "salary_floor": profile.salary_floor,
            "seniority": profile.seniority,
            "target_roles": profile.target_roles,
        },
        "breakdown_max": BREAKDOWN_MAX,
        "role_families": ["all", *ROLE_FAMILIES],
        "sources": [
            {"name": source.name, "type": source.source_type, "approval_required": source.approval_required, "description": source.description}
            for source in registry.enabled_sources()
        ],
    }


def command_fetch(_args: argparse.Namespace) -> dict[str, Any]:
    result = fetch_live_jobs()
    return {
        "count": len(result.jobs),
        "warnings": result.warnings,
        "snapshot": result.snapshot_path.name if result.snapshot_path else None,
    }


def command_snapshots(_args: argparse.Namespace) -> dict[str, Any]:
    snapshots = sorted(DEFAULT_SNAPSHOT_DIR.glob("jobs_*.json"), reverse=True) if DEFAULT_SNAPSHOT_DIR.exists() else []
    return {"snapshots": [path.name for path in snapshots]}


SENIORITY_LEVELS = ("junior", "mid", "senior", "lead", "staff")
MAX_LIST_ITEMS = 40
MAX_TEXT = 80
MAX_QUERIES = 15


def command_get_settings(_args: argparse.Namespace) -> dict[str, Any]:
    profile = load_profile_data()
    config = load_search_config()
    return {
        "profile": {
            "target_roles": profile.get("target_roles", []),
            "must_have_skills": profile.get("must_have_skills", []),
            "preferred_skills": profile.get("preferred_skills", []),
            "salary_floor": profile.get("salary_floor"),
            "seniority": profile.get("seniority"),
            "min_core_skills": profile.get("min_core_skills", 2),
            "hide_below_floor": profile.get("hide_below_floor", True),
        },
        "profile_is_example": profile_is_example(),
        "search": {
            "home_zip": config.home_zip,
            "location": config.location,
            "radius_miles": config.radius_miles,
            "queries": [{"query": q.query, "remote": q.remote} for q in config.queries],
            "jobspy_enabled": bool(config.jobspy.get("enabled", True)),
        },
        "search_is_example": search_config_is_example(),
        "jsearch_key_set": bool(load_secret("jsearch_api_key") or os.environ.get("JSEARCH_API_KEY") or os.environ.get("RAPIDAPI_KEY")),
        "geo_data_ready": PLACES_FILE.exists() and ZCTA_FILE.exists(),
        "limits": {"max_list_items": MAX_LIST_ITEMS, "max_text": MAX_TEXT, "max_queries": MAX_QUERIES, "seniority": list(SENIORITY_LEVELS)},
    }


def _clean_list(value: Any, field: str, lower: bool = False) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list")
    items: list[str] = []
    for item in value:
        text = " ".join(str(item).split())
        if not text:
            continue
        if len(text) > MAX_TEXT:
            raise ValueError(f"'{text[:30]}...' in {field} is longer than {MAX_TEXT} characters")
        text = text.lower() if lower else text
        if text not in items:
            items.append(text)
    if len(items) > MAX_LIST_ITEMS:
        raise ValueError(f"{field} can have at most {MAX_LIST_ITEMS} entries")
    return items


def command_save_settings(_args: argparse.Namespace) -> dict[str, Any]:
    payload = json.loads(sys.stdin.read() or "{}")
    profile_in = payload.get("profile") or {}
    must_have = _clean_list(profile_in.get("must_have_skills", []), "Must-have skills", lower=True)
    if not must_have:
        raise ValueError("Add at least one must-have skill")
    salary = profile_in.get("salary_floor")
    salary = int(salary) if salary not in (None, "") else None
    if salary is not None and not 0 <= salary <= 1_000_000:
        raise ValueError("Salary floor must be between 0 and 1,000,000")
    seniority = profile_in.get("seniority") or None
    if seniority is not None and seniority not in SENIORITY_LEVELS:
        raise ValueError("Unknown seniority level")
    min_core = int(profile_in.get("min_core_skills", 2))
    if not 0 <= min_core <= min(4, len(must_have)):
        raise ValueError(f"Core skills required must be between 0 and {min(4, len(must_have))}")
    profile = {
        "target_roles": _clean_list(profile_in.get("target_roles", []), "Target roles"),
        "must_have_skills": must_have,
        "preferred_skills": _clean_list(profile_in.get("preferred_skills", []), "Preferred skills", lower=True),
        "salary_floor": salary,
        "seniority": seniority,
        "min_core_skills": min_core,
        "hide_below_floor": bool(profile_in.get("hide_below_floor", True)),
    }

    # Validate everything before writing anything, so a rejected save changes nothing.
    search_in = payload.get("search") or {}
    queries = None
    if "queries" in search_in:
        queries = []
        for item in search_in["queries"] or []:
            text = " ".join(str((item or {}).get("query", "")).split())
            if not text:
                continue
            if len(text) > MAX_TEXT:
                raise ValueError(f"Search '{text[:30]}...' is longer than {MAX_TEXT} characters")
            queries.append({"query": text, "remote": bool(item.get("remote"))})
        if not queries:
            raise ValueError("Add at least one search")
        if len(queries) > MAX_QUERIES:
            raise ValueError(f"At most {MAX_QUERIES} searches (each one costs a JSearch request per fetch)")

    key = None
    if "jsearch_api_key" in payload:  # absent = unchanged, "" = remove
        key = str(payload.get("jsearch_api_key") or "").strip()
        if key and not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", key):
            raise ValueError("That doesn't look like a RapidAPI key")

    save_profile_data(profile)
    if queries is not None or "jobspy_enabled" in search_in:
        config_path = writable_search_config_path()
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        if queries is not None:
            raw["queries"] = queries
        if "jobspy_enabled" in search_in:
            raw.setdefault("jobspy", {})["enabled"] = bool(search_in["jobspy_enabled"])
        config_path.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    if key is not None:
        save_secret("jsearch_api_key", key or None)
    return {"ok": True}


def command_set_area(args: argparse.Namespace) -> dict[str, Any]:
    return save_search_area(args.zip, args.radius)


def command_decide(args: argparse.Namespace) -> dict[str, Any]:
    decisions = load_decisions()
    key = args.key.strip().lower()
    sets = {name: set(decisions[name]) for name in DECISION_LISTS}
    if args.action == "approve":
        sets["approved"].add(key)
        sets["rejected"].discard(key)
    elif args.action == "reject":
        sets["rejected"].add(key)
        sets["approved"].discard(key)
        sets["to_apply"].discard(key)
    elif args.action == "to_apply":
        sets["to_apply"].add(key)
        sets["approved"].discard(key)
        sets["rejected"].discard(key)
    elif args.action == "shortlist":
        sets["shortlist"].add(key)
    elif args.action == "clear":
        for name in DECISION_LISTS:
            sets[name].discard(key)
    for name in DECISION_LISTS:
        decisions[name] = sorted(sets[name])
    decisions["audit"].append({"at": datetime.now(timezone.utc).isoformat(), "action": args.action, "key": key, "via": "web"})
    save_decisions(decisions)
    return {"ok": True, "key": key, "action": args.action}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="job_finder_agent.api")
    commands = parser.add_subparsers(dest="command", required=True)

    rank = commands.add_parser("rank")
    rank.add_argument("--feed", default="latest")
    rank.add_argument("--sort", choices=["score", "pay", "location", "company"], default="score")
    rank.add_argument("--role-focus", choices=["all", *ROLE_FAMILIES], default="all")
    rank.add_argument("--min-skills", type=int, choices=range(0, 8))
    rank.add_argument("--pay-filter", choices=["on", "off"])
    rank.add_argument("--work-type", choices=WORK_TYPES, default="all")
    rank.add_argument("--salary-floor", type=int)
    rank.add_argument("--seniority", choices=SENIORITY_LEVELS)
    rank.set_defaults(handler=command_rank)

    commands.add_parser("fetch").set_defaults(handler=command_fetch)
    commands.add_parser("snapshots").set_defaults(handler=command_snapshots)
    commands.add_parser("get-settings").set_defaults(handler=command_get_settings)
    commands.add_parser("save-settings").set_defaults(handler=command_save_settings)

    area = commands.add_parser("set-area")
    area.add_argument("--zip", required=True)
    area.add_argument("--radius", type=int, choices=RADIUS_CHOICES, required=True)
    area.set_defaults(handler=command_set_area)

    decide = commands.add_parser("decide")
    decide.add_argument("--key", required=True)
    decide.add_argument("--action", choices=["approve", "reject", "to_apply", "shortlist", "clear"], required=True)
    decide.set_defaults(handler=command_decide)

    args = parser.parse_args(argv)
    try:
        payload = args.handler(args)
    except Exception as error:
        print(json.dumps({"error": str(error)}))
        return 1
    print(json.dumps(payload, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
