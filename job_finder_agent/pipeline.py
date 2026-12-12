from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .models import JobPosting, UserProfile
from .scoring import passes_area_filter, passes_pay_floor, passes_skill_gate, score_job
from .sources import deduplicate_jobs, extract_skills, merge_duplicate_postings


@dataclass
class RankedJob:
    job: JobPosting
    score: int
    reasons: list[str]
    breakdown: dict[str, int]


@dataclass
class JobCard:
    title: str
    company: str
    location: str
    remote: bool
    salary: int | None
    seniority: str | None
    source: str
    score: int
    fit_summary: str
    reasons: list[str]
    breakdown: dict[str, int]
    detail_panel: dict[str, Any] = field(default_factory=dict)

    @property
    def sort_key(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "salary": self.salary or 0,
            "location": self.location.lower(),
            "remote": 1 if self.remote else 0,
            "company": self.company.lower(),
        }


# Title phrases per role family. A job is in the family if its title contains any phrase.
ROLE_FAMILIES: dict[str, list[str]] = {
    "systems": [
        "systems engineer", "system engineer", "systems administrator", "system administrator",
        "sysadmin", "infrastructure engineer", "windows engineer", "server engineer",
        "messaging engineer", "exchange engineer", "microsoft 365 engineer", "m365 engineer",
        "it administrator", "network administrator", "systems analyst", "infrastructure analyst",
        "it analyst", "infrastructure administrator", "endpoint engineer", "euc engineer",
    ],
    "m365": ["microsoft 365", "m365", "office 365", "o365", "exchange", "messaging", "collaboration engineer"],
    "identity": ["identity", "iam", "entra", "active directory", "access management"],
    "cloud": ["cloud engineer", "cloud systems", "platform engineer", "azure engineer", "azure administrator"],
}


def _title_text(value: str) -> str:
    return " " + " ".join(re.sub(r"[^a-z0-9\s]", " ", (value or "").lower()).split()) + " "


def matches_role_family(title: str, family: str) -> bool:
    phrases = ROLE_FAMILIES.get(family)
    if not phrases:
        return True
    text = _title_text(title)
    return any(f" {phrase} " in text for phrase in phrases)


def normalize_jobs(raw_jobs: Iterable[dict[str, Any]]) -> list[JobPosting]:
    normalized: list[JobPosting] = []
    for raw in merge_duplicate_postings(deduplicate_jobs(list(raw_jobs))):
        job = JobPosting(
            title=str(raw.get("title") or "").strip(),
            company=str(raw.get("company") or "Unknown").strip(),
            location=str(raw.get("location") or "").strip(),
            remote=bool(raw.get("remote")),
            salary=raw.get("salary"),
            seniority=str(raw.get("seniority") or "").strip() or None,
            skills=extract_skills(f"{raw.get('title') or ''} {raw.get('description') or ''}", raw.get("skills")),
            description=str(raw.get("description") or "").strip(),
            source=str(raw.get("source") or "unknown").strip(),
            url=str(raw.get("url") or raw.get("hostedUrl") or "").strip() or None,
            via=str(raw.get("via") or "").strip() or None,
        )
        normalized.append(job)
    return normalized


def rank_jobs(raw_jobs: Iterable[dict[str, Any]], profile: UserProfile) -> list[RankedJob]:
    ranked: list[RankedJob] = []
    for job in normalize_jobs(raw_jobs):
        if not (passes_area_filter(job, profile) and passes_skill_gate(job, profile) and passes_pay_floor(job, profile)):
            continue
        result = score_job(job, profile)
        ranked.append(
            RankedJob(
                job=job,
                score=result.score,
                reasons=result.reasons,
                breakdown=result.breakdown,
            )
        )
    ranked.sort(key=lambda item: item.score, reverse=True)
    return ranked


def build_job_cards(ranked_jobs: Iterable[RankedJob]) -> list[JobCard]:
    cards: list[JobCard] = []
    for item in ranked_jobs:
        fit_summary = (
            f"Strong fit: {item.score}/100 based on role match, skill overlap, and location/salary alignment."
            if item.score >= 70
            else f"Moderate fit: {item.score}/100, with a few gaps in the strongest skill or title match."
            if item.score >= 50
            else f"Low fit: {item.score}/100 and likely needs more alignment on skill requirements or target role."
        )

        cards.append(
            JobCard(
                title=item.job.title,
                company=item.job.company,
                location=item.job.location,
                remote=item.job.remote,
                salary=item.job.salary,
                seniority=item.job.seniority,
                source=item.job.source,
                score=item.score,
                fit_summary=fit_summary,
                reasons=item.reasons,
                breakdown=item.breakdown,
                detail_panel={
                    "title": item.job.title,
                    "company": item.job.company,
                    "location": item.job.location,
                    "remote": item.job.remote,
                    "salary": item.job.salary,
                    "seniority": item.job.seniority,
                    "source": item.job.source,
                    "skills": item.job.skills,
                    "description": item.job.description,
                    "reasons": item.reasons,
                    "score": item.score,
                    "breakdown": item.breakdown,
                    "url": item.job.url,
                    "via": item.job.via,
                },
            )
        )
    return cards


def sort_job_cards(cards: Iterable[JobCard], sort_by: str = "score") -> list[JobCard]:
    ordered = list(cards)
    if sort_by == "pay":
        return sorted(ordered, key=lambda card: (card.salary or 0, card.score), reverse=True)
    if sort_by == "location":
        return sorted(ordered, key=lambda card: (0 if card.remote else 1, card.location.lower()))
    if sort_by == "score":
        return sorted(ordered, key=lambda card: card.score, reverse=True)
    if sort_by == "company":
        return sorted(ordered, key=lambda card: card.company.lower())
    return sorted(ordered, key=lambda card: card.score, reverse=True)
