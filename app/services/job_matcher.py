"""Deterministic, transparent Job Matching Agent (0-100 suitability score).

Scoring breakdown (100 points total):
- Skills overlap:  0-50 points
- Role fit:        0-20 points
- Location fit:    0-15 points
- Level/type fit:  0-15 points

Mandatory eligibility requirements are evaluated SEPARATELY from the numeric score.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.job import Job, JobMatch, JobState
from app.models.user import UserProfile
from app.services.state_machine import transition_job_state

YEARS_REQ_RE = re.compile(r"(\d+)\s*\+?\s*years?", re.IGNORECASE)
LEVEL_APPROX_YEARS = {
    "internship": 0,
    "entry": 1,
    "mid": 3,
    "senior": 6,
}


def _tokenize_requirements(text: str) -> list[str]:
    """Split a comma/newline-separated requirements string into normalized items."""
    parts = re.split(r"[,;\n|•]+", text or "")
    items: list[str] = []
    seen: set[str] = set()
    for part in parts:
        cleaned = part.strip(" .:")
        if not cleaned or len(cleaned) > 45:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            items.append(cleaned)
    return items


def _check_mandatory_eligibility(
    job: Job,
    profile: UserProfile,
    candidate_skills_lower: set[str],
) -> tuple[bool, list[str]]:
    """Evaluate mandatory eligibility requirements independently of score."""
    requirements = job.mandatory_requirements_json or []
    if not requirements:
        return True, ["No mandatory eligibility restrictions listed."]

    notes: list[str] = []
    passed = True
    profile_text = " ".join(
        [
            profile.summary or "",
            profile.location or "",
            " ".join(profile.skills_json or []),
            str(profile.experience_json or ""),
        ]
    ).lower()
    approx_years = LEVEL_APPROX_YEARS.get((profile.experience_level or "entry").lower(), 1)

    for req in requirements:
        req_str = str(req).strip()
        req_lower = req_str.lower()

        years_match = YEARS_REQ_RE.search(req_lower)
        if years_match:
            needed_years = int(years_match.group(1))
            if approx_years < needed_years:
                passed = False
                notes.append(
                    f"Missing mandatory experience: '{req_str}' (profile level implies ~{approx_years} yr)."
                )
                continue

        if "eligible to work" in req_lower or "work authorization" in req_lower:
            notes.append(f"Confirm manually if needed: '{req_str}'.")
            continue

        # Direct skill or profile text check
        if req_lower in candidate_skills_lower or req_lower in profile_text:
            notes.append(f"Satisfied: '{req_str}'.")
        else:
            passed = False
            notes.append(f"Missing mandatory requirement: '{req_str}'.")

    return passed, notes


def evaluate_job_match(job: Job, profile: UserProfile) -> dict:
    """Compute a transparent suitability evaluation dictionary for a job/profile pair."""
    candidate_skills = [s.strip() for s in (profile.skills_json or []) if s and s.strip()]
    candidate_skills_lower = {s.lower() for s in candidate_skills}

    required_items = _tokenize_requirements(job.requirements_text)
    if not required_items:
        # Fallback: match known candidate skills against description
        desc_lower = (job.description or "").lower()
        matching = [s for s in candidate_skills if s.lower() in desc_lower]
        missing: list[str] = []
        skills_score = min(50, len(matching) * 10)
    else:
        matching = []
        missing = []
        for req in required_items:
            req_l = req.lower()
            if req_l in candidate_skills_lower or any(
                cs in req_l or req_l in cs for cs in candidate_skills_lower if len(cs) >= 2
            ):
                matching.append(req)
            else:
                missing.append(req)
        ratio = len(matching) / len(required_items)
        skills_score = round(ratio * 50)

    # Role fit (0-20)
    title_lower = (job.title or "").lower()
    target_roles = [r.strip().lower() for r in (profile.target_roles_json or []) if r.strip()]
    if not target_roles:
        role_score = 12
    else:
        best_role_score = 0
        title_words = {w for w in re.findall(r"[a-z0-9]+", title_lower) if len(w) >= 2}
        for role in target_roles:
            if role in title_lower or title_lower in role:
                best_role_score = 20
                break
            role_words = {w for w in re.findall(r"[a-z0-9]+", role) if len(w) >= 2}
            if role_words:
                overlap = len(role_words & title_words) / len(role_words)
                best_role_score = max(best_role_score, round(overlap * 20))
        role_score = best_role_score

    # Location fit (0-15)
    job_loc = (job.location or "").lower()
    pref_locs = [l.strip().lower() for l in (profile.preferred_locations_json or []) if l.strip()]
    if "remote" in job_loc and (not pref_locs or "remote" in pref_locs):
        location_score = 15
    elif pref_locs and any(loc in job_loc for loc in pref_locs):
        location_score = 15
    elif not pref_locs:
        location_score = 10
    elif "hybrid" in job_loc or "remote" in job_loc:
        location_score = 10
    else:
        location_score = 4

    # Employment type & seniority fit (0-15)
    level_score = 8
    if (job.employment_type or "").lower() == (profile.employment_type or "").lower():
        level_score += 4
    pref_level = (profile.experience_level or "entry").lower()
    if pref_level in ("internship", "entry") and any(
        w in title_lower for w in ("senior", "staff", "principal", "lead")
    ):
        level_score = max(0, level_score - 6)
    else:
        level_score = min(15, level_score + 3)

    score_total = max(0, min(100, skills_score + role_score + location_score + level_score))
    eligibility_passed, eligibility_notes = _check_mandatory_eligibility(
        job, profile, candidate_skills_lower
    )

    explanation = (
        f"Score {score_total}/100 (skills {skills_score}/50, role {role_score}/20, "
        f"location {location_score}/15, level {level_score}/15). "
        f"Matched {len(matching)} skill(s), missing {len(missing)}. "
        f"Mandatory eligibility: {'PASSED' if eligibility_passed else 'FAILED'}."
    )

    return {
        "score_total": score_total,
        "score_breakdown_json": {
            "skills": skills_score,
            "role_fit": role_score,
            "location": location_score,
            "experience": level_score,
        },
        "matching_skills_json": matching,
        "missing_skills_json": missing,
        "eligibility_passed": eligibility_passed,
        "eligibility_notes_json": eligibility_notes,
        "explanation": explanation,
    }


def match_all_jobs(db: Session, profile: UserProfile) -> dict[str, int]:
    """Evaluate all jobs against `profile`, persist JobMatch, and shortlist eligible matches."""
    jobs = db.query(Job).all()
    min_score = int(profile.min_match_score if profile.min_match_score is not None else 70)
    now = datetime.now(timezone.utc)
    evaluated = 0
    shortlisted = 0

    for job in jobs:
        result = evaluate_job_match(job, profile)
        existing = (
            db.query(JobMatch)
            .filter(JobMatch.job_id == job.id, JobMatch.profile_id == profile.id)
            .first()
        )
        if existing:
            for key, val in result.items():
                setattr(existing, key, val)
            existing.evaluated_at = now
        else:
            db.add(JobMatch(job_id=job.id, profile_id=profile.id, evaluated_at=now, **result))
        evaluated += 1

        if (
            job.state == JobState.DISCOVERED.value
            and result["eligibility_passed"]
            and result["score_total"] >= min_score
        ):
            db.commit()
            transition_job_state(
                db,
                job,
                JobState.SHORTLISTED,
                actor="matcher_agent",
                reason=f"score={result['score_total']} >= min_score={min_score} and eligible",
                metadata={"score_total": result["score_total"], "min_score": min_score},
            )
            shortlisted += 1

    db.commit()
    return {
        "evaluated": evaluated,
        "shortlisted": shortlisted,
        "min_match_score": min_score,
    }
