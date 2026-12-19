"""Idempotent sample data seeding for local development and demos."""

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.models.approval import Application
from app.models.audit import AuditLog
from app.models.job import Job, JobMatch, JobState
from app.models.user import User, UserProfile


def compute_dedup_hash(company: str, title: str, location: str, url: str) -> str:
    """Compute a deterministic deduplication hash for a job listing."""
    normalized = "|".join(
        part.strip().lower() for part in (company, title, location, url)
    )
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _sample_jobs() -> list[dict]:
    now = datetime.now(timezone.utc)
    return [
        {
            "external_id": "demo-001",
            "source": "mock_feed",
            "company": "Northstar Analytics",
            "title": "Junior Python Backend Engineer",
            "location": "Remote (India)",
            "employment_type": "full_time",
            "description": (
                "Build REST APIs using FastAPI, SQLAlchemy, and PostgreSQL. "
                "Collaborate with data engineers on ETL pipelines and automated testing."
            ),
            "requirements_text": "Python, FastAPI, SQL, Git, REST APIs, Pytest",
            "mandatory_requirements_json": ["Python", "SQL", "Eligible to work in India"],
            "application_url": "https://careers.example.com/northstar/backend-eng",
            "state": JobState.PENDING_APPROVAL.value,
            "posted_at": now - timedelta(days=2),
            "expires_at": now + timedelta(days=28),
            "score_total": 88,
            "score_breakdown_json": {
                "skills": 42,
                "experience": 18,
                "location": 15,
                "role_fit": 13,
            },
            "matching_skills_json": ["Python", "FastAPI", "SQL", "Git", "Pytest"],
            "missing_skills_json": ["PostgreSQL tuning"],
            "eligibility_passed": True,
            "eligibility_notes_json": ["All mandatory requirements satisfied."],
            "explanation": "Strong match across core Python backend and API testing skills.",
        },
        {
            "external_id": "demo-002",
            "source": "mock_feed",
            "company": "Aurora FinTech",
            "title": "AI Application Engineer",
            "location": "Bengaluru, Hybrid",
            "employment_type": "full_time",
            "description": (
                "Develop LLM-assisted internal tools with strong safety guardrails, "
                "structured evaluation pipelines, and clean FastAPI microservices."
            ),
            "requirements_text": "Python, FastAPI, LLM APIs, Prompt Evaluation, Docker",
            "mandatory_requirements_json": ["Python", "API development"],
            "application_url": "https://careers.example.com/aurora/ai-app-eng",
            "state": JobState.SHORTLISTED.value,
            "posted_at": now - timedelta(days=1),
            "expires_at": now + timedelta(days=21),
            "score_total": 82,
            "score_breakdown_json": {
                "skills": 38,
                "experience": 16,
                "location": 14,
                "role_fit": 14,
            },
            "matching_skills_json": ["Python", "FastAPI", "REST APIs"],
            "missing_skills_json": ["Docker", "Production LLM evals"],
            "eligibility_passed": True,
            "eligibility_notes_json": ["Mandatory requirements satisfied."],
            "explanation": "High role alignment; resume tailoring recommended to highlight AI projects.",
        },
        {
            "external_id": "demo-003",
            "source": "mock_feed",
            "company": "Kite Cloud Systems",
            "title": "Software Engineer — Automation",
            "location": "Remote",
            "employment_type": "full_time",
            "description": (
                "Automate workflows and regression tests using Python, Playwright, and CI pipelines."
            ),
            "requirements_text": "Python, Playwright, Pytest, GitHub Actions, SQL",
            "mandatory_requirements_json": ["Python", "Automated testing"],
            "application_url": "https://careers.example.com/kite/swe-automation",
            "state": JobState.MANUAL_ACTION_REQUIRED.value,
            "posted_at": now - timedelta(days=4),
            "expires_at": now + timedelta(days=14),
            "score_total": 79,
            "score_breakdown_json": {
                "skills": 36,
                "experience": 15,
                "location": 15,
                "role_fit": 13,
            },
            "matching_skills_json": ["Python", "Pytest", "SQL"],
            "missing_skills_json": ["GitHub Actions"],
            "eligibility_passed": True,
            "eligibility_notes_json": ["Mandatory requirements satisfied."],
            "explanation": "Good fit for automation engineering.",
            "application": {
                "submission_method": "playwright",
                "status": JobState.MANUAL_ACTION_REQUIRED.value,
                "error_message": "CAPTCHA encountered on application form. Manual completion required.",
            },
        },
        {
            "external_id": "demo-004",
            "source": "mock_feed",
            "company": "Meridian Data Labs",
            "title": "Data Engineer (Python)",
            "location": "Hyderabad, Onsite",
            "employment_type": "full_time",
            "description": (
                "Maintain data ingestion jobs, validate schemas, and build SQL analytics tables."
            ),
            "requirements_text": "Python, SQL, Pandas, Airflow, AWS",
            "mandatory_requirements_json": ["Python", "SQL", "2+ years Airflow"],
            "application_url": "https://careers.example.com/meridian/data-eng",
            "state": JobState.DISCOVERED.value,
            "posted_at": now - timedelta(hours=12),
            "expires_at": now + timedelta(days=30),
            "score_total": 61,
            "score_breakdown_json": {
                "skills": 28,
                "experience": 12,
                "location": 10,
                "role_fit": 11,
            },
            "matching_skills_json": ["Python", "SQL"],
            "missing_skills_json": ["Airflow", "AWS"],
            "eligibility_passed": False,
            "eligibility_notes_json": ["Missing mandatory requirement: 2+ years Airflow."],
            "explanation": "Partial skill overlap; fails mandatory Airflow experience check.",
        },
        {
            "external_id": "demo-005",
            "source": "mock_feed",
            "company": "PulseHealth Tech",
            "title": "Full-Stack Python Developer",
            "location": "Remote",
            "employment_type": "full_time",
            "description": (
                "Build accessible dashboards with FastAPI, HTML, Tailwind CSS, and SQLite/Postgres."
            ),
            "requirements_text": "Python, FastAPI, HTML, CSS, JavaScript, SQL",
            "mandatory_requirements_json": ["Python", "Web development"],
            "application_url": "https://careers.example.com/pulsehealth/fullstack",
            "state": JobState.APPLIED.value,
            "posted_at": now - timedelta(days=6),
            "expires_at": now + timedelta(days=10),
            "score_total": 91,
            "score_breakdown_json": {
                "skills": 45,
                "experience": 18,
                "location": 15,
                "role_fit": 13,
            },
            "matching_skills_json": ["Python", "FastAPI", "HTML", "JavaScript", "SQL"],
            "missing_skills_json": [],
            "eligibility_passed": True,
            "eligibility_notes_json": ["All mandatory requirements satisfied."],
            "explanation": "Excellent match with full-stack Python & Tailwind skills.",
            "application": {
                "submission_method": "mock",
                "status": JobState.APPLIED.value,
                "confirmation_id": "CP-DEMO-2026-005",
                "confirmation_evidence": "Demo confirmation receipt recorded.",
                "submitted_at": now - timedelta(days=2),
            },
        },
        {
            "external_id": "demo-006",
            "source": "mock_feed",
            "company": "Orbit Retail AI",
            "title": "ML Ops Intern",
            "location": "Mumbai, Hybrid",
            "employment_type": "internship",
            "description": "Support model monitoring scripts and API deployment testing.",
            "requirements_text": "Python, Linux, Git, Docker",
            "mandatory_requirements_json": ["Python"],
            "application_url": "https://careers.example.com/orbit/mlops-intern",
            "state": JobState.FAILED.value,
            "posted_at": now - timedelta(days=5),
            "expires_at": now + timedelta(days=9),
            "score_total": 74,
            "score_breakdown_json": {
                "skills": 34,
                "experience": 14,
                "location": 14,
                "role_fit": 12,
            },
            "matching_skills_json": ["Python", "Git"],
            "missing_skills_json": ["Docker", "Linux admin"],
            "eligibility_passed": True,
            "eligibility_notes_json": ["Mandatory requirements satisfied."],
            "explanation": "Solid entry-level match.",
            "application": {
                "submission_method": "official_api",
                "status": JobState.FAILED.value,
                "error_message": "Upstream application endpoint returned HTTP 503.",
            },
        },
    ]


def seed_demo_data(db: Session) -> bool:
    """Seed one default local profile and sample jobs if the database is empty.

    Returns True if data was inserted, False if already populated.
    """
    existing_jobs = db.query(Job).count()
    if existing_jobs > 0:
        return False

    user = db.query(User).filter(User.email == "demo@careerpilot.local").first()
    if not user:
        user = User(
            email="demo@careerpilot.local",
            password_hash="DEMO_NO_LOGIN_CONFIGURED",
        )
        db.add(user)
        db.flush()

        profile = UserProfile(
            user_id=user.id,
            full_name="Demo Candidate",
            location="India (Remote / Hybrid)",
            summary="Python & AI developer building reliable FastAPI applications.",
            skills_json=["Python", "FastAPI", "SQL", "Git", "Pytest", "HTML", "JavaScript"],
            target_roles_json=["Python Backend Engineer", "AI Application Engineer"],
            preferred_locations_json=["Remote", "Bengaluru", "Hyderabad"],
            experience_level="entry",
            employment_type="full_time",
            min_match_score=70,
        )
        db.add(profile)
        db.flush()
    else:
        profile = user.profile

    for item in _sample_jobs():
        app_data = item.pop("application", None)
        score_total = item.pop("score_total")
        score_breakdown = item.pop("score_breakdown_json")
        matching_skills = item.pop("matching_skills_json")
        missing_skills = item.pop("missing_skills_json")
        eligibility_passed = item.pop("eligibility_passed")
        eligibility_notes = item.pop("eligibility_notes_json")
        explanation = item.pop("explanation")

        dedup_hash = compute_dedup_hash(
            item["company"], item["title"], item["location"], item["application_url"]
        )
        job = Job(dedup_hash=dedup_hash, **item)
        db.add(job)
        db.flush()

        if profile is not None:
            db.add(
                JobMatch(
                    job_id=job.id,
                    profile_id=profile.id,
                    score_total=score_total,
                    score_breakdown_json=score_breakdown,
                    matching_skills_json=matching_skills,
                    missing_skills_json=missing_skills,
                    eligibility_passed=eligibility_passed,
                    eligibility_notes_json=eligibility_notes,
                    explanation=explanation,
                )
            )

        if app_data is not None:
            db.add(Application(job_id=job.id, **app_data))

        db.add(
            AuditLog(
                actor="seed",
                event_type="JOB_SEEDED",
                job_id=job.id,
                from_state=None,
                to_state=job.state,
                metadata_json={"source": job.source},
            )
        )

    db.commit()
    return True
