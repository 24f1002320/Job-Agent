"""Tests for Phase 6: guarded application submission, duplicate prevention, and manual intervention."""

from urllib.parse import parse_qs, urlparse

import pytest

from app.config import get_settings
from app.models.job import Job, JobState
from app.services.application_agent import (
    SubmissionOutcome,
    SubmissionProvider,
    submit_approved_job,
)
from app.services.email_service import SENT_OUTBOX


@pytest.fixture(autouse=True)
def _clean_env(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("APPROVAL_AUTH_USERNAME", "admin")
    monkeypatch.setenv("APPROVAL_AUTH_PASSWORD", "test-secret-pw")
    monkeypatch.setenv("SECRET_KEY", "test-hmac-signing-key-123456")
    monkeypatch.setenv("SUBMITTER_MODE", "mock")
    get_settings.cache_clear()
    SENT_OUTBOX.clear()
    yield
    SENT_OUTBOX.clear()
    get_settings.cache_clear()


def _approve_job(client, job_id: int) -> None:
    assert client.post(f"/api/jobs/{job_id}/tailor").status_code == 200
    assert client.post(f"/api/jobs/{job_id}/request-approval").status_code == 200
    token = parse_qs(urlparse(SENT_OUTBOX[-1]["review_url"]).query)["token"][0]
    client.post(
        "/login",
        data={"username": "admin", "password": "test-secret-pw", "next_url": "/approvals"},
        follow_redirects=False,
    )
    review = client.get(f"/approvals/review?token={token}")
    marker = 'name="csrf_token" value="'
    start = review.text.index(marker) + len(marker)
    csrf = review.text[start : review.text.index('"', start)]
    res = client.post(
        "/approvals/confirm",
        data={"token": token, "action": "approve", "csrf_token": csrf},
    )
    assert res.status_code == 200


def test_submission_blocked_without_approval(client):
    shortlisted = client.get("/api/jobs?state=SHORTLISTED").json()[0]
    res = client.post(f"/api/jobs/{shortlisted['id']}/submit")
    assert res.status_code == 409
    assert "APPROVED" in res.json()["detail"]


def test_approved_mock_submission_records_evidence_and_blocks_duplicate(client):
    job_id = client.get("/api/jobs?state=SHORTLISTED").json()[0]["id"]
    _approve_job(client, job_id)

    sub = client.post(f"/api/jobs/{job_id}/submit")
    assert sub.status_code == 200, sub.text
    body = sub.json()
    assert body["status"] == JobState.APPLIED.value
    assert body["submission_method"] == "mock"
    assert body["confirmation_id"].startswith("MOCK-CP-")
    assert body["confirmation_evidence"]

    # Job state updated to APPLIED
    assert client.get(f"/api/jobs/{job_id}").json()["state"] == JobState.APPLIED.value

    # Duplicate submission must be blocked
    dup = client.post(f"/api/jobs/{job_id}/submit")
    assert dup.status_code == 409
    assert "Duplicate" in dup.json()["detail"]

    # History endpoint includes the application
    history = client.get("/api/applications").json()
    assert any(a["job_id"] == job_id and a["status"] == "APPLIED" for a in history)


def test_submission_blocked_if_resume_changed_after_approval(client):
    job_id = client.get("/api/jobs?state=SHORTLISTED").json()[0]["id"]
    _approve_job(client, job_id)

    # Regenerate resume AFTER approval -> snapshot hash no longer matches
    assert client.post(f"/api/jobs/{job_id}/tailor").status_code == 200

    res = client.post(f"/api/jobs/{job_id}/submit")
    assert res.status_code == 409
    assert "changed after approval" in res.json()["detail"].lower()


def test_captcha_and_errors_stop_safely(client, db_session):
    job_id = client.get("/api/jobs?state=SHORTLISTED").json()[0]["id"]
    job = db_session.query(Job).filter(Job.id == job_id).first()
    job.description = (job.description or "") + " [CAPTCHA]"
    db_session.commit()

    _approve_job(client, job_id)
    res = client.post(f"/api/jobs/{job_id}/submit")
    assert res.status_code == 200
    assert res.json()["status"] == JobState.MANUAL_ACTION_REQUIRED.value
    assert "CAPTCHA" in res.json()["error_message"]


def test_applied_without_evidence_is_downgraded_to_failed(client, db_session):
    class _NoEvidenceProvider(SubmissionProvider):
        @property
        def name(self) -> str:
            return "bad_mock"

        def submit(self, _job, _artifact) -> SubmissionOutcome:
            return SubmissionOutcome(status=JobState.APPLIED.value)

    job_id = client.get("/api/jobs?state=SHORTLISTED").json()[0]["id"]
    _approve_job(client, job_id)
    job = db_session.query(Job).filter(Job.id == job_id).first()

    app_record = submit_approved_job(db_session, job, provider=_NoEvidenceProvider())
    assert app_record.status == JobState.FAILED.value
    assert "without confirmation evidence" in app_record.error_message
    assert job.state == JobState.FAILED.value
