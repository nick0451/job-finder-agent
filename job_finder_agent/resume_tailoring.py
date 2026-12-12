from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .geo import resolve_place


@dataclass
class ResumeProfile:
    title: str = ""
    skills: list[str] = field(default_factory=list)
    experience_summary: str = ""
    focus_areas: list[str] = field(default_factory=list)
    raw_text: str = ""


def _extract_docx_text(path: str) -> str:
    with zipfile.ZipFile(path, "r") as archive:
        try:
            xml = archive.read("word/document.xml")
        except KeyError:
            return ""

    text = re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml.decode("utf-8", errors="ignore"))
    return " ".join(part for part in text if part)


def _contains_skill(text: str, token: str) -> bool:
    normalized = text.lower()
    token_lower = token.lower().strip()
    if not token_lower:
        return False
    if " " in token_lower:
        return token_lower in normalized
    return re.search(rf"\b{re.escape(token_lower)}\b", normalized) is not None


def build_resume_profile(resume_path: str | Path) -> ResumeProfile:
    path = str(resume_path)
    text = _extract_docx_text(path)
    normalized_text = re.sub(r"\s+", " ", text).strip()
    lower_text = normalized_text.lower()

    title_patterns = [
        r"(?i)\b(?:senior|lead|staff|principal|manager)?\s*(?:systems|cloud|platform|software|backend|data|devops|security|site|network)?\s*(?:engineer|developer|architect|administrator|specialist|analyst)\b",
        r"(?i)\b(?:senior|lead|staff|principal|manager)?\s*(?:systems|cloud|platform|software|backend|data|security|network)?\s*(?:engineer|developer|architect|administrator|specialist|analyst)\b",
    ]
    title = "Engineer"
    for pattern in title_patterns:
        match = re.search(pattern, lower_text)
        if match:
            title = match.group(0).strip()
            break

    if title.lower() == "engineer" and "systems engineer" in lower_text:
        title = "Senior Systems Engineer" if "senior systems engineer" in lower_text else "Systems Engineer"

    skill_tokens = [
        "python",
        "fastapi",
        "django",
        "flask",
        "postgres",
        "postgresql",
        "sql",
        "aws",
        "docker",
        "kubernetes",
        "terraform",
        "redis",
        "node",
        "javascript",
        "typescript",
        "react",
        "go",
        "rust",
        "java",
        "csharp",
        "sqlalchemy",
        "pandas",
        "spark",
        "airflow",
        "ml",
        "ai",
        "backend",
        "api",
        "cloud",
        "microservices",
        "exchange",
        "entra id",
        "microsoft 365",
        "windows server",
        "hyper-v",
        "proxmox",
        "kvm",
        "cisco",
        "unifi",
        "virtualization",
        "active directory",
        "identity",
        "powershell",
        "windows",
    ]
    found_skills = [token.lower() for token in skill_tokens if _contains_skill(lower_text, token)]

    summary = normalized_text[:500] if normalized_text else "Experienced technology professional with a strong systems and platform focus."
    focus_areas = []
    for area in ["backend", "api", "cloud", "platform", "data", "ai", "virtualization", "identity", "systems"]:
        if _contains_skill(lower_text, area):
            focus_areas.append(area)

    return ResumeProfile(
        title=title.title(),
        skills=found_skills,
        experience_summary=summary,
        focus_areas=focus_areas,
        raw_text=text,
    )


def _parse_salary_floor_from_notes(notes: str) -> int | None:
    if not notes:
        return None
    normalized = notes.lower()
    match = re.search(r"(?:\$\s*|\b)(\d{3,6})\s*(k)\b", normalized)
    if match:
        return int(match.group(1)) * 1000
    match = re.search(r"(?:\$\s*|\b)(\d{5,6})\b", normalized)
    if match:
        return int(match.group(1))
    return None


def build_conversation_profile(conversation_text: str, resume_profile: dict[str, Any] | ResumeProfile | None = None) -> dict[str, Any]:
    notes = conversation_text or ""
    notes_lower = notes.lower()
    resume = resume_profile

    if isinstance(resume, ResumeProfile):
        resume_dict = {
            "title": resume.title,
            "skills": resume.skills,
            "focus_areas": resume.focus_areas,
        }
    elif isinstance(resume, dict):
        resume_dict = resume
    else:
        resume_dict = {"title": "Engineer", "skills": [], "focus_areas": []}

    target_roles = []
    title = str(resume_dict.get("title") or "Engineer")
    if title:
        target_roles.append(title)
    if "systems" in title.lower() or "systems" in notes_lower:
        target_roles.append("Systems Engineer")
    if "cloud" in " ".join(str(item) for item in resume_dict.get("focus_areas", [])) or "cloud" in notes_lower:
        target_roles.append("Cloud Engineer")
    if "identity" in " ".join(str(item) for item in resume_dict.get("focus_areas", [])) or "identity" in notes_lower or "entra" in " ".join(str(skill) for skill in resume_dict.get("skills", [])):
        target_roles.append("Identity Engineer")
    if "backend" in " ".join(str(item) for item in resume_dict.get("focus_areas", [])) or "backend" in notes_lower:
        target_roles.append("Backend Engineer")

    target_roles = [role.strip() for role in target_roles if role and role.strip()]
    target_roles = list(dict.fromkeys(target_roles))

    skill_pool = [str(skill).lower() for skill in resume_dict.get("skills", [])]
    must_have_skills = []
    preferred_order = [
        "exchange",
        "entra id",
        "microsoft 365",
        "windows server",
        "hyper-v",
        "proxmox",
        "kvm",
        "cisco",
        "unifi",
        "virtualization",
        "identity",
        "cloud",
        "python",
        "fastapi",
        "postgres",
        "aws",
        "docker",
        "kubernetes",
        "api",
    ]
    for skill in preferred_order:
        if skill in skill_pool:
            must_have_skills.append(skill)
    if not must_have_skills:
        must_have_skills = skill_pool[:5]

    preferred_locations = []
    if "remote" in notes_lower:
        preferred_locations.append("remote")
    for words_before, state in re.findall(r"([a-z][a-z .'-]*?),\s*([a-z]{2})\b", notes_lower):
        # Keep the longest trailing run of words (up to 3) that is a real town, e.g. "open to fort collins" -> "fort collins".
        words = words_before.split()
        for size in range(min(3, len(words)), 0, -1):
            city = " ".join(words[-size:])
            if resolve_place(f"{city}, {state}"):
                place = f"{city}, {state}"
                if place not in preferred_locations:
                    preferred_locations.append(place)
                break
    if "hybrid" in notes_lower:
        preferred_locations.append("hybrid")
    if not preferred_locations:
        preferred_locations = ["remote"]

    preferred_skills = []
    for skill in skill_pool:
        if skill not in must_have_skills:
            preferred_skills.append(skill)

    seniority = "senior" if "senior" in title.lower() or "senior" in notes_lower or "lead" in notes_lower else "mid"
    salary_floor = _parse_salary_floor_from_notes(notes)

    return {
        "title": title,
        "skills": skill_pool,
        "experience_summary": resume_dict.get("experience_summary", ""),
        "focus_areas": resume_dict.get("focus_areas", []),
        "target_roles": target_roles,
        "must_have_skills": must_have_skills,
        "preferred_skills": preferred_skills,
        "preferred_locations": list(dict.fromkeys(preferred_locations)),
        "salary_floor": salary_floor,
        "seniority": seniority,
        "approval_required": True,
        "conversation_notes": notes,
    }


def build_applicant_profile(resume_path: str | Path, conversation_notes: str | None = None) -> dict[str, Any]:
    resume_profile = build_resume_profile(resume_path)
    resume_dict = {
        "title": resume_profile.title,
        "skills": resume_profile.skills,
        "experience_summary": resume_profile.experience_summary,
        "focus_areas": resume_profile.focus_areas,
    }
    return build_conversation_profile(conversation_notes or "", resume_dict)


def tailor_resume_to_job(
    profile: dict[str, Any] | ResumeProfile,
    job: dict[str, Any],
    approved_by_user: bool = False,
) -> dict[str, Any]:
    if isinstance(profile, ResumeProfile):
        profile_dict = {
            "title": profile.title,
            "skills": profile.skills,
            "experience_summary": profile.experience_summary,
            "focus_areas": profile.focus_areas,
        }
    else:
        profile_dict = profile

    job_title = str(job.get("title") or "")
    job_skills = [str(skill).lower() for skill in (job.get("skills") or [])]
    description = str(job.get("description") or "")

    matched_skills = [skill for skill in profile_dict.get("skills", []) if skill in job_skills]
    if not matched_skills:
        matched_skills = [skill for skill in job_skills if skill in profile_dict.get("skills", [])]

    highlighted = matched_skills[:5] or profile_dict.get("skills", [])[:5]

    if not approved_by_user:
        return {
            "summary": "Resume tailoring requires explicit human approval before any revision can be sent.",
            "highlighted_skills": highlighted,
            "title_alignment": job_title,
            "priority_strengths": [
                "Strong backend delivery",
                "Production systems experience",
                "Alignment with target role requirements",
            ],
            "approved": False,
            "approval_required": True,
            "requires_human_approval": True,
            "status": "awaiting_human_approval",
        }

    summary = (
        f"Backend-focused engineer with experience building scalable {', '.join(highlighted[:3]) if highlighted else 'core software'} systems."
    )

    if "python" in job_skills and "python" in profile_dict.get("skills", []):
        summary = "Python-focused backend engineer with experience building APIs, data services, and scalable production systems."

    if "api" in description.lower() and "api" in " ".join(profile_dict.get("focus_areas", [])):
        summary = f"Backend engineer with strong API experience and a track record of shipping production-ready systems aligned to {job_title}."

    return {
        "summary": summary,
        "highlighted_skills": highlighted,
        "title_alignment": job_title,
        "priority_strengths": [
            "Strong backend delivery",
            "Production systems experience",
            "Alignment with target role requirements",
        ],
        "approved": True,
        "approval_required": True,
        "requires_human_approval": False,
        "status": "approved_for_submission",
    }
