from __future__ import annotations

import re
from functools import lru_cache
from abc import ABC, abstractmethod
from typing import Any, Iterable

from .models import JobPosting
from .user_config import profile_skills


class BaseJobSource(ABC):
    @abstractmethod
    def fetch_jobs(self) -> list[JobPosting]:
        raise NotImplementedError


# Canonical skill -> phrases that count as that skill. Canonical names match the
# skill names used in UserProfile so scoring lines up without extra mapping.
SKILL_VOCABULARY: dict[str, list[str]] = {
    # Microsoft 365 / messaging / identity
    "exchange": ["exchange", "exchange server", "exchange online", "exo"],
    "exchange online": ["exchange online", "exo"],
    "hybrid exchange": ["hybrid exchange", "exchange hybrid"],
    "microsoft 365": ["microsoft 365", "m365", "office 365", "o365"],
    "entra id": ["entra id", "entra", "azure ad", "azure active directory", "aad"],
    "identity": ["identity", "iam", "identity and access management", "identity management"],
    "active directory": ["active directory", "ad ds", "on-prem ad"],
    "windows server": ["windows server", "windows servers"],
    "powershell": ["powershell"],
    "intune": ["intune", "endpoint manager"],
    "sccm": ["sccm", "mecm", "configuration manager"],
    "group policy": ["group policy", "gpo"],
    "mfa": ["mfa", "multi-factor", "multifactor"],
    "conditional access": ["conditional access"],
    "okta": ["okta"],
    "sharepoint": ["sharepoint"],
    "teams": ["microsoft teams"],
    "purview": ["purview"],
    "defender": ["defender"],
    "migration": ["migration", "migrations", "migrate", "migrating"],
    "security": ["security"],
    "cryptography": ["cryptography", "pki", "certificates"],
    "dns": ["dns"],
    # Infrastructure
    "virtualization": ["virtualization", "virtualisation"],
    "vmware": ["vmware", "vsphere", "esxi"],
    "hyper-v": ["hyper-v", "hyperv"],
    "proxmox": ["proxmox"],
    "cisco": ["cisco"],
    "unifi": ["unifi"],
    "cloud": ["cloud"],
    "azure": ["azure"],
    "linux": ["linux"],
    # General engineering stack
    "python": ["python"],
    "fastapi": ["fastapi"],
    "django": ["django"],
    "flask": ["flask"],
    "postgres": ["postgres", "postgresql"],
    "sql": ["sql"],
    "aws": ["aws"],
    "docker": ["docker"],
    "kubernetes": ["kubernetes", "k8s"],
    "terraform": ["terraform"],
    "redis": ["redis"],
    "javascript": ["javascript"],
    "typescript": ["typescript"],
    "react": ["react"],
    "go": ["golang"],
    "rust": ["rust"],
    "java": ["java"],
    "csharp": ["c#", "csharp"],
    "pandas": ["pandas"],
    "spark": ["spark"],
    "airflow": ["airflow"],
}

_SKILL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (canonical, re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(alias) for alias in aliases) + r")(?![a-z0-9])"))
    for canonical, aliases in SKILL_VOCABULARY.items()
]


def _extract_salary(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value)
    numbers = re.findall(r"\d[\d,]*(?:\.\d+)?", text)
    if not numbers:
        return None
    normalized = numbers[0].replace(",", "")
    return int(float(normalized))


def extract_skills(text: str, provided: Iterable[str] | None = None) -> list[str]:
    """Union of skills the source declared and vocabulary skills found in the text."""
    found: list[str] = []
    seen: set[str] = set()
    for skill in provided or []:
        lowered = str(skill).strip().lower()
        if lowered and lowered not in seen:
            found.append(lowered)
            seen.add(lowered)
    lowered_text = (text or "").lower()
    for canonical, pattern in _SKILL_PATTERNS + _profile_patterns(tuple(profile_skills())):
        if canonical not in seen and pattern.search(lowered_text):
            found.append(canonical)
            seen.add(canonical)
    return found


@lru_cache(maxsize=8)
def _profile_patterns(skills: tuple[str, ...]) -> list[tuple[str, re.Pattern[str]]]:
    known = set(SKILL_VOCABULARY)
    return [
        (skill, re.compile(r"(?<![a-z0-9])" + re.escape(skill) + r"(?![a-z0-9])"))
        for skill in skills if skill not in known
    ]


def _infer_seniority(title: str, metadata: list[dict[str, Any]] | None = None) -> str | None:
    combined = f"{title} " + " ".join(str(item.get("value", "")) for item in metadata or [])
    lower = combined.lower()
    if "staff" in lower:
        return "staff"
    if "lead" in lower:
        return "lead"
    if "senior" in lower:
        return "senior"
    if "mid" in lower:
        return "mid"
    if "junior" in lower:
        return "junior"
    if "intern" in lower:
        return "intern"
    return None


def deduplicate_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for job in jobs:
        key = (
            (job.get("url") or "")
            or f"{(job.get('company') or '').strip().lower()}|{(job.get('title') or '').strip().lower()}|{(job.get('description') or '').strip().lower()}"
        )
        if not key:
            continue
        if key in seen:
            continue
        seen.add(key)
        unique.append(job)
    return unique


_COMPANY_SUFFIXES = re.compile(r"\b(inc|llc|ltd|corp|corporation|co|company)\b")
_COMPANY_REGIONS = re.compile(r"\s+(north america|americas|usa|us|global|international)$")


def _signature_text(value: str) -> str:
    text = re.sub(r"[^a-z0-9\s]", " ", (value or "").lower())
    return " ".join(text.split())


def posting_signature(job: dict[str, Any]) -> str:
    """Cross-source identity: same company + title + (remote or city) is the same opening."""
    company = " ".join(_COMPANY_SUFFIXES.sub(" ", _signature_text(job.get("company") or "")).split())
    company = _COMPANY_REGIONS.sub("", company)
    title = _signature_text(job.get("title") or "")
    if job.get("remote"):
        place = "remote"
    else:
        place = _signature_text(str(job.get("location") or "").split(",")[0])
    return f"{company}|{title}|{place}"


def merge_duplicate_postings(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse the same opening seen on several boards/channels into one richer record."""
    merged: dict[str, dict[str, Any]] = {}
    for job in jobs:
        key = posting_signature(job)
        existing = merged.get(key)
        if existing is None:
            merged[key] = dict(job)
            continue
        if len(job.get("description") or "") > len(existing.get("description") or ""):
            existing["description"] = job["description"]
        for field_name in ("salary", "url", "seniority"):
            if not existing.get(field_name) and job.get(field_name):
                existing[field_name] = job[field_name]
        existing["skills"] = extract_skills("", list(existing.get("skills") or []) + list(job.get("skills") or []))
        channels = {part for part in f"{existing.get('via') or ''}+{job.get('via') or ''}".split("+") if part}
        existing["via"] = "+".join(sorted(channels)) or None
        sources = {part for part in f"{existing.get('source') or ''}+{job.get('source') or ''}".split("+") if part}
        existing["also_seen_on"] = sorted(sources - {existing.get("source")})
    return list(merged.values())


class GreenhouseAdapter(BaseJobSource):
    def __init__(self, payload: dict[str, Any], company: str | None = None):
        self.payload = payload or {}
        self.company = company

    def fetch_jobs(self) -> list[JobPosting]:
        jobs = []
        for raw in self.payload.get("jobs", []):
            title = raw.get("title", "")
            location = raw.get("location", "")
            if isinstance(location, dict):
                location = location.get("name", "")
            description = raw.get("description", "") or raw.get("content", "")
            departments = raw.get("departments") or []
            department = departments[0].get("name") if departments else None
            company = (raw.get("company") or "").strip() or self.company or department or "Unknown"
            job = JobPosting(
                title=title,
                company=company,
                location=location,
                remote=bool(raw.get("remote")) or "remote" in str(location).lower() or "distributed" in str(location).lower(),
                salary=_extract_salary(raw.get("salary")),
                seniority=raw.get("seniority") or _infer_seniority(title, raw.get("metadata") or []),
                skills=extract_skills(f"{title} {description}", raw.get("skills")),
                description=description,
                source="greenhouse",
                url=str(raw.get("url") or raw.get("absolute_url") or raw.get("hostedUrl") or "").strip() or None,
            )
            jobs.append(job)
        return jobs


class LeverAdapter(BaseJobSource):
    def __init__(self, payload: dict[str, Any], company: str | None = None):
        self.payload = payload or {}
        self.company = company

    def fetch_jobs(self) -> list[JobPosting]:
        jobs = []
        for raw in self.payload.get("data", []):
            title = raw.get("text", "")
            categories = raw.get("categories", {})
            location = ", ".join(categories.get("location", [])) if categories.get("location") else ""
            team = ", ".join(categories.get("team", [])) if categories.get("team") else None
            company = (raw.get("company") or "").strip() or self.company or team or "Unknown"
            description = raw.get("description", "") or raw.get("descriptionPlain", "")
            job = JobPosting(
                title=title,
                company=company,
                location=location,
                remote="remote" in str(location).lower() or "distributed" in str(location).lower(),
                salary=_extract_salary(raw.get("salary")),
                seniority=_infer_seniority(title, []),
                skills=extract_skills(f"{title} {description}", raw.get("skills")),
                description=description,
                source="lever",
                url=str(raw.get("hostedUrl") or raw.get("url") or "").strip() or None,
            )
            jobs.append(job)
        return jobs
