from __future__ import annotations

import re
from typing import Iterable

from .geo import STATES, closest_point_in_state, distance_miles, posting_state, resolve_place
from .models import JobPosting, ScoreResult, UserProfile


def _normalize_text(value: str) -> str:
    if not value:
        return ""
    return re.sub(r"[^a-z0-9+\s-]", " ", value.lower()).replace("-", " ")


def _skill_key(skill: str) -> str:
    return _normalize_text(skill).strip()


def _contains_any(text: str, values: Iterable[str]) -> bool:
    normalized_text = _normalize_text(text)
    return any(value and _normalize_text(value) in normalized_text for value in values)


def _match_count(requirements: list[str], available: set[str]) -> int:
    count = 0
    for requirement in requirements:
        key = _skill_key(requirement)
        if key and key in available:
            count += 1
    return count


def _seniority_rank(level: str | None) -> int:
    mapping = {"intern": 1, "junior": 2, "mid": 3, "senior": 4, "lead": 5, "staff": 6}
    if not level:
        return 0
    return mapping.get(level.lower(), 0)


COUNTRY_ONLY_LOCATIONS = {"", "united states", "united states of america", "us", "usa"}


def _place_text(value: str) -> str:
    return " ".join(_normalize_text(value).split())


def _area_places(profile: UserProfile) -> set[str]:
    """Preferred places, accepting both 'boulder co' and 'boulder colorado' spellings."""
    places: set[str] = set()
    for loc in profile.normalized_locations():
        place = _place_text(loc)
        if not place or place == "remote":
            continue
        places.add(place)
        words = place.split()
        if len(words) > 1 and words[-1] in STATES:
            places.add(" ".join(words[:-1] + [STATES[words[-1]]]))
    return places


def _is_remote_posting(job: JobPosting) -> bool:
    location_text = _place_text(job.location)
    return job.remote or any(token in location_text for token in ["remote", "distributed"])


def distance_from_home(job: JobPosting, profile: UserProfile) -> float | None:
    if not profile.home_coordinates:
        return None
    resolved = resolve_place(job.location, tuple(profile.home_coordinates))
    if not resolved:
        return None
    return round(distance_miles(profile.home_coordinates, resolved[1]), 1)


def location_status(job: JobPosting, profile: UserProfile) -> str:
    """Deterministic location class: 'remote', 'in_area', 'unclear' (unknown place), or 'outside'.

    With home_coordinates + radius_miles set, known places are judged by straight-line
    distance from home. Otherwise the preferred_locations list is matched by name.
    """
    if _is_remote_posting(job):
        return "remote"
    location_text = _place_text(job.location)
    if profile.home_coordinates and profile.radius_miles:
        miles = distance_from_home(job, profile)
        if miles is not None:
            return "in_area" if miles <= profile.radius_miles else "outside"
        state = posting_state(job.location)
        if state:
            # Town unknown (e.g. New England towns are not Census places): if nothing in that
            # state is within the radius, the job cannot be either.
            nearest = closest_point_in_state(state, tuple(profile.home_coordinates))
            return "outside" if nearest is not None and nearest > profile.radius_miles else "unclear"
    if any(f" {place} " in f" {location_text} " for place in _area_places(profile)):
        return "in_area"
    if location_text in COUNTRY_ONLY_LOCATIONS:
        return "unclear"
    return "outside"


def passes_area_filter(job: JobPosting, profile: UserProfile) -> bool:
    """With area_only on, hide on-site/hybrid postings outside the preferred places.

    Remote postings pass only if the profile accepts remote work. Country-only or blank
    locations are kept so the user can judge them, since boards often use them for remote roles.
    """
    if not profile.area_only:
        return True
    status = location_status(job, profile)
    if status == "remote":
        return "remote" in profile.normalized_locations()
    return status in ("in_area", "unclear")


# Point weights; they sum to 100. Skills and pay drive the ranking, the title only nudges it.
WEIGHTS = {"title": 5, "must_have": 45, "preferred": 15, "location": 10, "salary": 20, "seniority": 5}

# A title counts as an IT-role match if it pairs a role word with a domain word
# (e.g. "IT Administrator", "Infrastructure Analyst"), even when it is not a target role.
TITLE_ROLE_WORDS = ("engineer", "administrator", "admin", "analyst", "architect", "specialist", "consultant", "manager", "lead")
TITLE_DOMAIN_WORDS = (
    "systems", "system", "infrastructure", "it", "network", "cloud", "microsoft", "m365", "365", "identity", "iam",
    "messaging", "exchange", "windows", "endpoint", "security", "server", "azure", "active directory", "collaboration", "euc",
)


def core_skill_hits(job: JobPosting, profile: UserProfile) -> int:
    available = {_skill_key(skill) for skill in job.skill_set()}
    return _match_count(profile.must_have_skills or [], available)


def passes_skill_gate(job: JobPosting, profile: UserProfile) -> bool:
    return not profile.min_core_skills or core_skill_hits(job, profile) >= profile.min_core_skills


def passes_pay_floor(job: JobPosting, profile: UserProfile) -> bool:
    """Hide postings whose listed pay is under the floor; postings without pay stay visible."""
    if not profile.hide_below_floor or not profile.salary_floor or not job.salary:
        return True
    return job.salary >= profile.salary_floor


def _title_matches(title: str, profile: UserProfile) -> bool:
    normalized = _normalize_text(title)
    if any(role and role in normalized for role in (_normalize_text(r) for r in profile.target_roles)):
        return True
    words = f" {' '.join(normalized.split())} "
    return any(f" {w} " in words for w in TITLE_ROLE_WORDS) and any(f" {w} " in words for w in TITLE_DOMAIN_WORDS)


def score_job(job: JobPosting, profile: UserProfile) -> ScoreResult:
    reasons: list[str] = []
    breakdown: dict[str, int] = {
        "title": 0,
        "must_have": 0,
        "preferred": 0,
        "location": 0,
        "salary": 0,
        "seniority": 0,
    }

    available_skills = {_skill_key(skill) for skill in job.skill_set()}
    if _title_matches(job.title, profile):
        breakdown["title"] = WEIGHTS["title"]
        reasons.append(f"Title is an IT role in your area of work: {job.title}")
    else:
        reasons.append(f"Title is not a close match to target roles: {job.title}")

    must_have = profile.must_have_skills or []
    must_have_total = len(must_have)
    must_have_hits = _match_count(must_have, available_skills)
    if must_have_total:
        breakdown["must_have"] = int((must_have_hits / must_have_total) * WEIGHTS["must_have"])
        if must_have_hits == must_have_total:
            reasons.append(f"All must-have skills matched: {', '.join(must_have)}")
        else:
            reasons.append(
                f"Matched {must_have_hits}/{must_have_total} must-have skills; missing some core requirements."
            )
    else:
        breakdown["must_have"] = 10
        reasons.append("No explicit must-have skill list provided; treated as neutral.")

    preferred_skills = profile.preferred_skills or []
    preferred_hits = _match_count(preferred_skills, available_skills)
    preferred_total = len(preferred_skills)
    if preferred_total:
        breakdown["preferred"] = int((preferred_hits / preferred_total) * WEIGHTS["preferred"])
        if preferred_hits:
            reasons.append(f"Preferred skill overlap: {preferred_hits}/{preferred_total}")
    else:
        breakdown["preferred"] = 0

    location_value = profile.normalized_locations()
    location_score = 0
    if location_value:
        status = location_status(job, profile)
        if status == "remote":
            if "remote" in location_value or any(token in location_value for token in ["remote", "usa"]):
                location_score = 10
                reasons.append("Remote/location preference is compatible with the posting.")
            else:
                location_score = 5
                reasons.append("Posting is remote, but it does not match the preferred location profile closely.")
        elif status == "in_area":
            location_score = 10
            miles = distance_from_home(job, profile)
            if miles is not None:
                reasons.append(f"Location is {miles} mi from home, within the {profile.radius_miles:g} mi radius: {job.location}")
            else:
                reasons.append(f"Location matches user preference set: {job.location}")
        elif status == "unclear":
            location_score = 5
            reasons.append(f"Location could not be placed on the map; check the commute: {job.location or 'not listed'}")
        else:
            location_score = 2
            reasons.append(f"Location differs from preferred regions: {job.location}")
    else:
        location_score = 10
        reasons.append("No location preference set; neutral score used.")
    breakdown["location"] = location_score

    salary_score = 0
    if profile.salary_floor and job.salary is not None:
        if job.salary >= profile.salary_floor:
            salary_score = WEIGHTS["salary"]
            reasons.append(f"Salary meets the floor: ${job.salary:,}")
        elif job.salary > 0:
            ratio = min(job.salary / profile.salary_floor, 1.0)
            salary_score = int(ratio * WEIGHTS["salary"] * 0.75)
            reasons.append(f"Salary is below the floor but within range: ${job.salary:,}")
    elif profile.salary_floor:
        salary_score = WEIGHTS["salary"] // 2
        reasons.append("Salary floor is set, but the posting has no explicit salary data.")
    else:
        salary_score = WEIGHTS["salary"]
        reasons.append("No salary threshold defined; neutral score used.")
    breakdown["salary"] = salary_score

    seniority_score = 0
    if profile.seniority and job.seniority:
        user_rank = _seniority_rank(profile.seniority)
        job_rank = _seniority_rank(job.seniority)
        if user_rank and job_rank:
            if job_rank >= user_rank:
                seniority_score = WEIGHTS["seniority"]
                reasons.append(f"Seniority matches user target: {job.seniority}")
            elif job_rank == user_rank - 1:
                seniority_score = WEIGHTS["seniority"] // 2
                reasons.append("Seniority is slightly below the preferred target.")
            else:
                seniority_score = 0
                reasons.append("Seniority is a poor fit for the target profile.")
    elif profile.seniority:
        seniority_score = WEIGHTS["seniority"] // 2
        reasons.append("Seniority target is set but the job does not declare level explicitly.")
    else:
        seniority_score = WEIGHTS["seniority"]
        reasons.append("No seniority preference defined; neutral score used.")
    breakdown["seniority"] = seniority_score

    total_score = sum(breakdown.values())
    total_score = max(0, min(100, total_score))

    return ScoreResult(score=total_score, reasons=reasons, breakdown=breakdown)
