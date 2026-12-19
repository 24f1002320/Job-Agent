"""Tests for Phase 3: job discovery, deduplication, expiry, eligibility, and matching scores."""

from app.api.profile import get_or_create_default_profile
from app.models.job import Job, JobState
from app.services.job_discovery import MockJobProvider, discover_jobs
from app.services.job_matcher import evaluate_job_match, match_all_jobs


def test_discovery_filters_duplicates_and_expired_jobs(db_session):
    provider = MockJobProvider()
    first_run = discover_jobs(db_session, provider=provider)
    assert first_run["provider"] == "mock_feed"
    assert first_run["fetched"] == 5
    assert first_run["inserted"] == 3  # 1 duplicate + 1 expired skipped
    assert first_run["duplicates_skipped"] == 1
    assert first_run["expired_skipped"] == 1

    # Re-running the same feed must insert zero duplicates
    second_run = discover_jobs(db_session, provider=provider)
    assert second_run["inserted"] == 0
    assert second_run["duplicates_skipped"] == 4


def test_matching_score_breakdown_and_separate_eligibility(db_session):
    discover_jobs(db_session, provider=MockJobProvider())
    profile = get_or_create_default_profile(db_session)
    profile.skills_json = ["Python", "FastAPI", "SQL", "SQLAlchemy", "Git", "Pytest"]
    profile.target_roles_json = ["Python Backend Engineer"]
    profile.preferred_locations_json = ["Remote"]
    profile.experience_level = "entry"
    profile.employment_type = "full_time"
    profile.min_match_score = 75
    db_session.commit()

    vertex = db_session.query(Job).filter(Job.company == "Vertex Labs").first()
    res_good = evaluate_job_match(vertex, profile)
    assert res_good["eligibility_passed"] is True
    assert res_good["score_total"] >= 75
    assert sum(res_good["score_breakdown_json"].values()) == res_good["score_total"]
    assert "Python" in res_good["matching_skills_json"]

    # Mandatory eligibility must fail for Senior Platform Engineer (5+ years Kubernetes)
    stratos = db_session.query(Job).filter(Job.company == "Stratos Infrastructure").first()
    res_ineligible = evaluate_job_match(stratos, profile)
    assert res_ineligible["eligibility_passed"] is False
    assert any("Kubernetes" in note for note in res_ineligible["eligibility_notes_json"])


def test_match_all_shortlists_only_eligible_jobs_above_threshold(db_session):
    discover_jobs(db_session, provider=MockJobProvider())
    profile = get_or_create_default_profile(db_session)
    profile.skills_json = ["Python", "FastAPI", "SQL", "SQLAlchemy", "Git", "Pytest"]
    profile.target_roles_json = ["Python Backend Engineer"]
    profile.preferred_locations_json = ["Remote"]
    profile.experience_level = "entry"
    profile.min_match_score = 75
    db_session.commit()

    summary = match_all_jobs(db_session, profile)
    assert summary["evaluated"] == 3
    assert summary["shortlisted"] >= 1

    vertex = db_session.query(Job).filter(Job.company == "Vertex Labs").first()
    stratos = db_session.query(Job).filter(Job.company == "Stratos Infrastructure").first()
    assert vertex.state == JobState.SHORTLISTED.value
    assert stratos.state == JobState.DISCOVERED.value


def test_discovery_api_endpoints_and_ranking(client):
    status = client.get("/api/discovery/status")
    assert status.status_code == 200
    assert status.json()["job_source_provider"] == "mock"

    run = client.post("/api/discovery/run")
    assert run.status_code == 200
    body = run.json()
    assert body["discovery"]["inserted"] == 3
    assert body["discovery"]["duplicates_skipped"] == 1
    assert body["discovery"]["expired_skipped"] == 1
    assert body["matching"]["evaluated"] >= 3

    # Verify ranked list (descending by score)
    jobs = client.get("/api/jobs?sort=score_desc").json()
    scores = [j["score_total"] for j in jobs]
    assert scores == sorted(scores, reverse=True)

    rematch = client.post("/api/jobs/match-all")
    assert rematch.status_code == 200
