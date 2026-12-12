from __future__ import annotations

import json
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any

from .models import JobPosting
from .pipeline import rank_jobs
from .source_registry import SourceRegistry, build_default_registry
from .sources import GreenhouseAdapter, LeverAdapter, extract_skills


@dataclass
class IngestionResult:
    jobs: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


class JobIngestionOrchestrator:
    def __init__(self, registry: SourceRegistry | None = None):
        self.registry = registry or build_default_registry()

    def build_review_queue(self, jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
        review_queue: list[dict[str, Any]] = []
        source_map = {source.name: source for source in self.registry.enabled_sources()}

        for job in jobs:
            source_name = str(job.get("source") or "unknown").strip().lower()
            source_cfg = source_map.get(source_name)
            approval_required = bool(source_cfg and source_cfg.approval_required)
            status = "pending_approval" if approval_required else "ready"
            review_queue.append({
                "title": str(job.get("title") or "Unknown role").strip(),
                "company": str(job.get("company") or "Unknown").strip(),
                "location": str(job.get("location") or "Remote").strip(),
                "source": source_name,
                "approval_required": approval_required,
                "status": status,
            })

        return review_queue

    def pull_jobs_from_file(self, path: str | Path) -> IngestionResult:
        file_path = Path(path)
        raw = json.loads(file_path.read_text(encoding="utf-8"))
        jobs = raw if isinstance(raw, list) else raw.get("jobs", [])
        if not isinstance(jobs, list):
            raise ValueError("JSON job feed must be a list or contain a top-level jobs array.")

        normalized_jobs = []
        warnings: list[str] = []
        for source in self.registry.enabled_sources():
            if source.approval_required:
                warnings.append(f"Manual approval required before using source: {source.name}")

        for job in jobs:
            job_record = {
                "title": str(job.get("title") or "Unknown role").strip(),
                "company": str(job.get("company") or job.get("team") or "Unknown").strip(),
                "location": str(job.get("location") or "Remote").strip(),
                "remote": bool(job.get("remote")) or "remote" in str(job.get("location") or "").lower(),
                "salary": job.get("salary"),
                "seniority": str(job.get("seniority") or "").strip() or None,
                "skills": extract_skills(f"{job.get('title') or ''} {job.get('description') or ''}", job.get("skills")),
                "description": str(job.get("description") or "").strip(),
                "source": str(job.get("source") or "unknown").strip(),
                "url": str(job.get("url") or job.get("hostedUrl") or "").strip() or None,
                "via": job.get("via"),
            }
            normalized_jobs.append(job_record)

        deduped = list({
            (
                (job.get("title") or "").strip().lower(),
                (job.get("company") or "").strip().lower(),
                (job.get("location") or "").strip().lower(),
                (job.get("description") or "").strip().lower(),
            ): job
            for job in normalized_jobs
        }.values())

        return IngestionResult(jobs=deduped, warnings=warnings)

    def scrape_json_sources_from_directory(self, directory: str | Path) -> IngestionResult:
        root = Path(directory)
        jobs: list[dict[str, Any]] = []
        warnings: list[str] = []

        for source_file in sorted(root.glob("*.json")):
            payload = json.loads(source_file.read_text(encoding="utf-8"))
            source_name = source_file.stem.lower()
            if source_name == "greenhouse":
                jobs.extend(job.to_record() for job in GreenhouseAdapter(payload).fetch_jobs())
            elif source_name == "lever":
                jobs.extend(job.to_record() for job in LeverAdapter(payload).fetch_jobs())
            else:
                jobs.extend(self.pull_jobs_from_file(source_file).jobs)

            source_config = next((item for item in self.registry.enabled_sources() if item.name == source_name), None)
            if source_config and source_config.approval_required:
                warnings.append(f"Manual approval required before using source: {source_config.name}")

        deduped = list({
            (
                (job.get("title") or "").strip().lower(),
                (job.get("company") or "").strip().lower(),
                (job.get("location") or "").strip().lower(),
                (job.get("description") or "").strip().lower(),
            ): job
            for job in jobs
        }.values())
        return IngestionResult(jobs=deduped, warnings=warnings)

    def ingest_all(self) -> IngestionResult:
        jobs: list[dict[str, Any]] = []
        warnings: list[str] = []

        for source in self.registry.enabled_sources():
            if source.approval_required:
                warnings.append(f"Manual approval required before using source: {source.name}")
            jobs.extend([
                {
                    "title": f"Example {source.name} Role",
                    "company": f"{source.name.title()} Co",
                    "location": "Remote",
                    "remote": True,
                    "salary": 180000,
                    "seniority": "senior",
                    "skills": ["python", "fastapi", "postgres"],
                    "description": f"Example posting from {source.name}.",
                    "source": source.name,
                }
            ])

        return IngestionResult(jobs=jobs, warnings=warnings)

    def ranked_jobs(self, profile: Any):
        result = self.ingest_all()
        return rank_jobs(result.jobs, profile)
