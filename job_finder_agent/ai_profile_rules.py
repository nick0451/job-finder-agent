from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AIProfileRuleSet:
    role_focus: list[str] = field(default_factory=list)
    evidence_constraints: list[str] = field(default_factory=list)
    writing_constraints: list[str] = field(default_factory=list)
    tone: str = "professional, concise, evidence-led"


def build_ai_profile_rules() -> AIProfileRuleSet:
    return AIProfileRuleSet(
        role_focus=[
            "python backend engineering",
            "API and platform systems",
            "cloud-native production delivery",
            "startup and high-velocity product engineering",
        ],
        evidence_constraints=[
            "Only describe experience that appears in the candidate resume",
            "Do not invent tools, companies, metrics, or achievements",
            "Keep bullet changes minimal and targeted to the job posting",
            "Favor evidence that matches the posting's required stack and responsibilities",
            "Require human approval before any resume revision is sent",
        ],
        writing_constraints=[
            "Use concise, professional language",
            "Emphasize actual match with job requirements",
            "Keep the resume consistent with the canonical document",
            "Prefer targeted edits over rewriting the whole resume",
            "Do not submit any variant without an explicit approval step",
        ],
    )


def build_profile_prompt(profile: dict[str, Any], job: dict[str, Any]) -> str:
    rules = build_ai_profile_rules()
    return (
        "You are generating a resume-tailored summary for a matching job. "
        "Use only the facts in the provided profile and the job description. "
        "Do not invent credentials or experience. "
        "Human approval is required before any resume revision is sent. "
        f"Profile title: {profile.get('title', '')}. "
        f"Profile skills: {', '.join(profile.get('skills', []))}. "
        f"Focus areas: {', '.join(profile.get('focus_areas', []))}. "
        f"Job title: {job.get('title', '')}. "
        f"Job skills: {', '.join(job.get('skills', []))}. "
        f"Job description: {job.get('description', '')}. "
        f"Role focus: {', '.join(rules.role_focus)}. "
        f"Constraints: {'; '.join(rules.evidence_constraints)}. "
        f"Writing style: {rules.tone}."
    )
