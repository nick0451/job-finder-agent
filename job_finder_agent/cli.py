from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .geo import resolve_place, zip_coordinates
from .ingestion import JobIngestionOrchestrator
from .live_sources import fetch_live_jobs, latest_snapshot, load_search_config
from .models import UserProfile
from .user_config import load_profile_data
from .pipeline import ROLE_FAMILIES, matches_role_family, normalize_jobs, rank_jobs


HOME_LOCATION = ""  # unset until the user picks a ZIP; the real home comes from search_config
DEFAULT_RADIUS_MILES = 50


def search_area() -> tuple[str, tuple[float, float] | None, float, str | None]:
    """(label, coordinates, radius, zip) from the search config, so search and filter agree."""
    try:
        config = load_search_config()
    except (OSError, ValueError, KeyError):
        return HOME_LOCATION, None, DEFAULT_RADIUS_MILES, None
    resolved = resolve_place(config.location)
    coords = zip_coordinates(config.home_zip or "") or (resolved[1] if resolved else None)
    return config.location, coords, float(config.radius_miles), config.home_zip


def build_default_profile() -> UserProfile:
    """The user's profile from profile.json (or profile.example.json) plus the search area."""
    home_label, home_coordinates, radius_miles, _zip = search_area()
    data = load_profile_data()
    return UserProfile(
        target_roles=list(data.get("target_roles", [])),
        must_have_skills=[str(skill).lower() for skill in data.get("must_have_skills", [])],
        preferred_skills=[str(skill).lower() for skill in data.get("preferred_skills", [])],
        preferred_locations=["remote", home_label.lower()] if home_label else ["remote"],
        salary_floor=data.get("salary_floor"),
        seniority=data.get("seniority"),
        area_only=True,
        min_core_skills=int(data.get("min_core_skills", 2)),
        hide_below_floor=bool(data.get("hide_below_floor", True)),
        home_coordinates=home_coordinates,
        radius_miles=radius_miles,
    )


def demo_jobs() -> list[dict[str, Any]]:
    return [
        {
            "title": "Senior Python Engineer",
            "company": "Acme",
            "location": "Remote",
            "remote": True,
            "salary": 210000,
            "seniority": "senior",
            "skills": ["python", "fastapi", "postgres", "aws", "docker"],
            "description": "Build Python APIs and cloud-native backend systems.",
            "source": "greenhouse",
        },
        {
            "title": "Marketing Manager",
            "company": "Brand Co",
            "location": "New York, NY",
            "remote": False,
            "salary": 120000,
            "seniority": "mid",
            "skills": ["marketing", "seo", "copywriting"],
            "description": "Lead brand campaigns and customer engagement.",
            "source": "lever",
        },
        {
            "title": "Backend Engineer",
            "company": "Northwind",
            "location": "Remote",
            "remote": True,
            "salary": 185000,
            "seniority": "senior",
            "skills": ["python", "postgres", "kubernetes", "docker"],
            "description": "Build internal APIs using Python and modern cloud tooling.",
            "source": "greenhouse",
        },
    ]


def load_jobs_from_path(path: str) -> list[dict[str, Any]]:
    file_path = Path(path)
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if isinstance(raw, list):
        return raw
    if isinstance(raw, dict) and "jobs" in raw:
        return raw["jobs"]
    raise ValueError("JSON file must contain a list of jobs or a top-level jobs array.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Rank jobs against a deterministic user profile.")
    parser.add_argument("--demo", action="store_true", help="Use built-in sample jobs.")
    parser.add_argument("--jobs", type=str, help="Path to a JSON file containing job objects.")
    parser.add_argument("--sources", type=str, help="Path to a folder of source JSON files to ingest.")
    parser.add_argument("--live", action="store_true", help="Fetch fresh jobs from JSearch/JobSpy using search_config.json.")
    parser.add_argument("--channels", type=str, help="Comma-separated live channels to use (jsearch,jobspy). Default: all enabled.")
    parser.add_argument("--config", type=str, help="Path to a search config JSON (default: search_config.json).")
    parser.add_argument("--latest", action="store_true", help="Re-rank the most recent live snapshot without fetching.")
    parser.add_argument("--top", type=int, default=15, help="How many ranked jobs to print.")
    parser.add_argument("--role-focus", choices=["all", *ROLE_FAMILIES], default="all", help="Only show titles in this role family.")
    args = parser.parse_args()

    if args.live:
        config = load_search_config(args.config) if args.config else load_search_config()
        channels = [item.strip() for item in args.channels.split(",")] if args.channels else None
        result = fetch_live_jobs(config, channels=channels)
        jobs = result.jobs
        for warning in result.warnings:
            print(f"Warning: {warning}")
        print(f"Fetched {len(jobs)} unique jobs; snapshot saved to {result.snapshot_path}\n")
    elif args.latest:
        snapshot = latest_snapshot()
        if not snapshot:
            print("No live snapshot yet. Run with --live first.")
            return
        jobs = load_jobs_from_path(str(snapshot))
        print(f"Loaded {len(jobs)} jobs from {snapshot}\n")
    elif args.demo:
        jobs = demo_jobs()
    elif args.jobs:
        jobs = load_jobs_from_path(args.jobs)
    elif args.sources:
        result = JobIngestionOrchestrator().scrape_json_sources_from_directory(args.sources)
        jobs = result.jobs
        if result.warnings:
            print("Warnings:")
            for warning in result.warnings:
                print(f" - {warning}")
    else:
        print("No input provided. Use --live, --latest, --demo, --jobs <path-to-jobs.json>, or --sources <source-folder>")
        return

    profile = build_default_profile()
    jobs = [job for job in jobs if matches_role_family(str(job.get("title") or ""), args.role_focus)]
    ranked = rank_jobs(jobs, profile)
    hidden = len(normalize_jobs(jobs)) - len(ranked)

    print("Top ranked opportunities")
    if hidden:
        print(f"({hidden} on-site/hybrid jobs more than {profile.radius_miles:g} mi from {search_area()[0]} hidden)")
    print("=" * 60)
    for index, item in enumerate(ranked[: args.top], start=1):
        print(f"{index}. {item.job.title} @ {item.job.company}")
        print(f"   score: {item.score}/100 | location: {item.job.location} | remote: {str(item.job.remote).lower()}")
        pay = f"${item.job.salary:,}" if item.job.salary else "n/a"
        print(f"   pay: {pay} | source: {item.job.source}{f' via {item.job.via}' if item.job.via else ''}")
        if item.job.url:
            print(f"   link: {item.job.url}")
        print("   reasons:")
        for reason in item.reasons[:3]:
            print(f"     - {reason}")
        print()


if __name__ == "__main__":
    main()
