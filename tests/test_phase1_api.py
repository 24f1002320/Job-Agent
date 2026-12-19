"""Integration tests for Phase 1 FastAPI dashboard and REST API."""


def test_health_endpoint(client):
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["llm_provider"] == "mock"
    assert body["email_provider"] == "console"


def test_dashboard_html_renders(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "CareerPilot AI" in res.text
    assert "Application Dashboard" in res.text


def test_stats_counts_seeded_jobs(client):
    res = client.get("/api/stats")
    assert res.status_code == 200
    stats = res.json()
    assert stats["total_jobs"] == 6
    assert stats["pending_approval"] == 1
    assert stats["applied"] == 1
    assert stats["manual_action_required"] == 1
    assert stats["failed"] == 1


def test_list_jobs_filter_search_and_sort(client):
    # Default sort is score_desc
    all_jobs = client.get("/api/jobs").json()
    assert len(all_jobs) == 6
    scores = [j["score_total"] for j in all_jobs]
    assert scores == sorted(scores, reverse=True)

    # Filter by state
    pending = client.get("/api/jobs?state=PENDING_APPROVAL").json()
    assert len(pending) == 1
    assert pending[0]["company"] == "Northstar Analytics"

    # Search
    searched = client.get("/api/jobs?q=playwright").json()
    assert len(searched) == 1
    assert searched[0]["company"] == "Kite Cloud Systems"

    # Min score + eligible only
    filtered = client.get("/api/jobs?min_score=80&eligible_only=true").json()
    assert all(j["score_total"] >= 80 and j["eligibility_passed"] for j in filtered)

    # Invalid state returns 400
    bad = client.get("/api/jobs?state=NOT_A_STATE")
    assert bad.status_code == 400


def test_job_detail_and_html_page(client):
    jobs = client.get("/api/jobs").json()
    job_id = jobs[0]["id"]

    api_res = client.get(f"/api/jobs/{job_id}")
    assert api_res.status_code == 200
    assert api_res.json()["id"] == job_id

    page_res = client.get(f"/jobs/{job_id}")
    assert page_res.status_code == 200
    assert jobs[0]["company"] in page_res.text

    missing = client.get("/api/jobs/99999")
    assert missing.status_code == 404


def test_protected_states_blocked_on_generic_transition_endpoint(client):
    discovered = client.get("/api/jobs?state=DISCOVERED").json()[0]
    for protected in ("APPROVED", "SUBMITTING", "APPLIED"):
        res = client.post(
            f"/api/jobs/{discovered['id']}/transition",
            json={"target_state": protected, "reason": "attempt bypass"},
        )
        assert res.status_code == 403


def test_valid_non_protected_transition_via_api(client):
    discovered = client.get("/api/jobs?state=DISCOVERED").json()[0]
    res = client.post(
        f"/api/jobs/{discovered['id']}/transition",
        json={"target_state": "SHORTLISTED", "reason": "manual review"},
    )
    assert res.status_code == 200
    assert res.json()["state"] == "SHORTLISTED"
