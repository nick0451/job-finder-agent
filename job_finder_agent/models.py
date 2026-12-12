from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class JobPosting:
    title: str
    company: str
    location: str
    remote: bool = False
    salary: int | None = None
    seniority: str | None = None
    skills: list[str] = field(default_factory=list)
    description: str = ""
    source: str = "unknown"
    url: str | None = None
    via: str | None = None

    def skill_set(self) -> set[str]:
        return {skill.lower().strip() for skill in self.skills if skill and skill.strip()}

    def to_record(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "company": self.company,
            "location": self.location,
            "remote": self.remote,
            "salary": self.salary,
            "seniority": self.seniority,
            "skills": list(self.skills),
            "description": self.description,
            "source": self.source,
            "url": self.url,
            "via": self.via,
        }


@dataclass
class UserProfile:
    target_roles: list[str] = field(default_factory=list)
    must_have_skills: list[str] = field(default_factory=list)
    preferred_skills: list[str] = field(default_factory=list)
    preferred_locations: list[str] = field(default_factory=list)
    salary_floor: int | None = None
    seniority: str | None = None
    experience_years: int | None = None
    area_only: bool = False
    home_coordinates: tuple[float, float] | None = None
    radius_miles: float | None = None
    min_core_skills: int = 0
    hide_below_floor: bool = False

    def normalized_locations(self) -> set[str]:
        return {loc.lower().strip() for loc in self.preferred_locations if loc and loc.strip()}


@dataclass
class ScoreResult:
    score: int
    reasons: list[str]
    breakdown: dict[str, int]

    def as_dict(self) -> dict[str, Any]:
        return {"score": self.score, "reasons": self.reasons, "breakdown": self.breakdown}
