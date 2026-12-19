"""Tests for Phase 5: secure, authenticated, expiring, single-use approval workflow.

Verifies that:
- Opening an approval link (GET) NEVER mutates state or submits an application.
- Unauthenticated POST and bad CSRF tokens are rejected.
- Invalid, expired, replayed, superseded, and stale-snapshot tokens are rejected.
- Valid approval sets job state to APPROVED and submits NO real application in Phase 5.
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from app.config import get_settings
from app.models.approval import Application, ApprovalRequest
from app.models.job import Job, JobState
from app.services.auth import get_session
from app.services.email_service import SENT_OUTBOX


@pytest.fixture(autouse=True)
def _clean_env_and_outbox(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("APPROVAL_AUTH_USERNAME", "admin")
    monkeypatch.setenv("APPROVAL_AUTH_PASSWORD", "test-secret-pw")
    monkeypatch.setenv("SECRET_KEY", "test-hmac-signing-key-123456")
    get_settings.cache_clear()
    SENT_OUTBOX.clear()
    yield
    SENT_OUTBOX.clear()
    get_settings.cache_clear()


def _prepare_job_with_approval(client) -> tuple[int, str, int]:
    """Tailor a SHORTLISTED job and send an approval request. Returns (job_id, raw_token, req_id)."""
    shortlisted = client.get("/api/jobs?state=SHORTLISTED").json()[0]
    job_id = shortlisted["id"]
    assert client.post(f"/api/jobs/{job_id}/tailor").status_code == 200

    res = client.post(f"/api/jobs/{job_id}/request-approval")
    assert res.status_code == 200, res.text
    req_id = res.json()["id"]

    assert len(SENT_OUTBOX) >= 1
    review_url = SENT_OUTBOX[-1]["review_url"]
    token = parse_qs(urlparse(review_url).query)["token"][0]
    return job_id, token, req_id


def _login_and_get_csrf(client, token: str) -> str:
    login_res = client.post(
        "/login",
        data={"username": "admin", "password": "test-secret-pw", "next_url": "/approvals"},
        follow_redirects=False,
    )
    assert login_res.status_code == 303
    # Fetch the review page to extract the rendered CSRF token bound to the session
    review = client.get(f"/approvals/review?token={token}")
    assert review.status_code == 200
    marker = 'name="csrf_token" value="'
    start = review.text.index(marker) + len(marker)
    end = review.text.index('"', start)
    return review.text[start:end]


def test_get_review_is_readonly_and_never_submits(client):
    job_id, token, _req_id = _prepare_job_with_approval(client)

    res = client.get(f"/approvals/review?token={token}")
    assert res.status_code == 200
    assert "Read-only preview" in res.text

    # Job MUST remain PENDING_APPROVAL after GET
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["state"] == JobState.PENDING_APPROVAL.value


def test_unauthenticated_and_bad_csrf_post_rejected(client):
    job_id, token, _req_id = _prepare_job_with_approval(client)

    # No session cookie -> 401
    unauth = client.post(
        "/approvals/confirm",
        data={"token": token, "action": "approve", "csrf_token": "anything"},
    )
    assert unauth.status_code == 401

    # Logged in, wrong CSRF -> 403
    _login_and_get_csrf(client, token)
    bad_csrf = client.post(
        "/approvals/confirm",
        data={"token": token, "action": "approve", "csrf_token": "wrong-csrf"},
    )
    assert bad_csrf.status_code == 403
    assert client.get(f"/api/jobs/{job_id}").json()["state"] == JobState.PENDING_APPROVAL.value


def test_valid_approval_and_replay_rejected_no_submission(client, db_session):
    job_id, token, _req_id = _prepare_job_with_approval(client)
    csrf = _login_and_get_csrf(client, token)

    # Plaintext token must NEVER be stored in DB
    stored = db_session.query(ApprovalRequest).filter(ApprovalRequest.job_id == job_id).first()
    assert stored.token_hash != token
    assert token not in stored.token_hash

    apps_before = db_session.query(Application).filter(Application.job_id == job_id).count()

    ok = client.post(
        "/approvals/confirm",
        data={"token": token, "action": "approve", "csrf_token": csrf},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["job_state"] == JobState.APPROVED.value
    assert body["submission_triggered"] is False

    # No application record created in Phase 5
    apps_after = db_session.query(Application).filter(Application.job_id == job_id).count()
    assert apps_after == apps_before

    # Replay attempt must be rejected with 409
    replay = client.post(
        "/approvals/confirm",
        data={"token": token, "action": "approve", "csrf_token": csrf},
    )
    assert replay.status_code == 409


def test_invalid_and_expired_tokens_rejected(client, db_session):
    job_id, token, req_id = _prepare_job_with_approval(client)
    csrf = _login_and_get_csrf(client, token)

    # Invalid token -> 404
    invalid = client.post(
        "/approvals/confirm",
        data={"token": "completely-invalid-token", "action": "approve", "csrf_token": csrf},
    )
    assert invalid.status_code == 404

    # Expire the token deterministically
    req = db_session.query(ApprovalRequest).filter(ApprovalRequest.id == req_id).first()
    req.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    db_session.commit()

    expired_get = client.get(f"/approvals/review?token={token}")
    assert expired_get.status_code == 410
    expired_post = client.post(
        "/approvals/confirm",
        data={"token": token, "action": "approve", "csrf_token": csrf},
    )
    assert expired_post.status_code == 410
    assert client.get(f"/api/jobs/{job_id}").json()["state"] == JobState.PENDING_APPROVAL.value


def test_data_change_invalidates_approval_and_supersedes_old_token(client):
    job_id, old_token, _req_id = _prepare_job_with_approval(client)
    csrf = _login_and_get_csrf(client, old_token)

    # Regenerate a new tailored resume version -> changes artifact_hash -> snapshot mismatch
    assert client.post(f"/api/jobs/{job_id}/tailor").status_code == 200

    stale = client.post(
        "/approvals/confirm",
        data={"token": old_token, "action": "approve", "csrf_token": csrf},
    )
    assert stale.status_code == 409
    assert "changed" in stale.json()["detail"].lower()

    # Re-issue a fresh approval request -> old token is now SUPERSEDED, new token works
    reissue = client.post(f"/api/jobs/{job_id}/request-approval")
    assert reissue.status_code == 200
    new_token = parse_qs(urlparse(SENT_OUTBOX[-1]["review_url"]).query)["token"][0]

    assert client.get(f"/approvals/review?token={old_token}").status_code == 409
    new_csrf = _login_and_get_csrf(client, new_token)
    rej = client.post(
        "/approvals/confirm",
        data={"token": new_token, "action": "reject", "csrf_token": new_csrf},
    )
    assert rej.status_code == 200
    assert rej.json()["job_state"] == JobState.REJECTED.value
