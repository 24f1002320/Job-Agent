"""Deterministic approval token, snapshot hash, and single-use verification service.

Security invariants:
- No AI/LLM logic participates in approval verification.
- Opening an approval link (GET) NEVER modifies job state or submits an application.
- Plaintext tokens are never persisted; only SHA-256(token) is stored.
- Every token is bound to an exact snapshot_hash of job data + tailored artifact version.
- Any modification to job or artifact invalidates the approval and requires fresh approval.
- Tokens are expiring and strictly single-use.
- Phase 5 records APPROVED/REJECTED only; it NEVER submits a real application.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.approval import ApprovalRequest
from app.models.artifact import TailoredArtifact
from app.models.audit import AuditLog
from app.models.job import Job, JobState
from app.services.email_service import (
    ApprovalEmailPayload,
    EmailProvider,
    build_email_provider,
)
from app.services.state_machine import transition_job_state


class ApprovalError(Exception):
    """Typed approval verification error carrying an HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


def hash_token(raw_token: str) -> str:
    return hashlib.sha256((raw_token or "").encode("utf-8")).hexdigest()


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_snapshot_hash(job: Job, artifact: TailoredArtifact | None) -> str:
    """Deterministic SHA-256 binding approval to exact job data and resume version."""
    parts = [
        str(job.id),
        job.company or "",
        job.title or "",
        job.location or "",
        job.application_url or "",
        job.requirements_text or "",
        str(artifact.id) if artifact else "no-artifact",
        str(artifact.version) if artifact else "0",
        artifact.artifact_hash if artifact else "no-hash",
    ]
    return hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()


def _latest_artifact(db: Session, job_id: int) -> TailoredArtifact | None:
    return (
        db.query(TailoredArtifact)
        .filter(TailoredArtifact.job_id == job_id)
        .order_by(TailoredArtifact.version.desc())
        .first()
    )


def create_approval_request(
    db: Session,
    job: Job,
    *,
    email_provider: EmailProvider | None = None,
    ttl_hours: int | None = None,
) -> tuple[ApprovalRequest, str]:
    """Create a single-use expiring approval request and send the notification email.

    Returns (approval_request, raw_token) — raw_token is only returned to the caller
    for email delivery/testing and is never stored in the database.
    """
    settings = get_settings()
    artifact = _latest_artifact(db, job.id)
    if artifact is None:
        raise ApprovalError(
            "Generate a tailored resume and cover letter before requesting approval.",
            status_code=400,
        )

    if job.state not in (
        JobState.RESUME_GENERATED.value,
        JobState.PENDING_APPROVAL.value,
    ):
        raise ApprovalError(
            f"Approval request cannot be created when job is in state '{job.state}'.",
            status_code=409,
        )

    # Supersede any prior unused PENDING tokens for this job so only the latest is valid.
    db.query(ApprovalRequest).filter(
        ApprovalRequest.job_id == job.id,
        ApprovalRequest.status == "PENDING",
    ).update({"status": "SUPERSEDED"})

    raw_token = secrets.token_urlsafe(32)
    snapshot = compute_snapshot_hash(job, artifact)
    ttl = ttl_hours if ttl_hours is not None else settings.approval_token_ttl_hours
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=max(1, ttl))

    req = ApprovalRequest(
        job_id=job.id,
        artifact_id=artifact.id,
        token_hash=hash_token(raw_token),
        snapshot_hash=snapshot,
        status="PENDING",
        expires_at=expires_at,
    )
    db.add(req)
    db.flush()

    review_url = f"{settings.app_base_url.rstrip('/')}/approvals/review?token={quote(raw_token)}"
    latest_match = max(job.matches, key=lambda m: m.evaluated_at) if job.matches else None
    attachments = [
        Path(p) for p in (artifact.pdf_path, artifact.cover_letter_pdf_path) if p
    ]

    provider = email_provider or build_email_provider()
    email_payload = ApprovalEmailPayload(
        to_email=settings.approval_recipient_email,
        subject=f"[CareerPilot AI] Approval needed: {job.title} at {job.company}",
        company=job.company,
        job_title=job.title,
        suitability_score=latest_match.score_total if latest_match else None,
        application_url=job.application_url,
        review_url=review_url,
        artifact_version=artifact.version,
        artifact_hash_short=artifact.artifact_hash[:10],
        cover_letter_preview=artifact.cover_letter_text,
        expires_at_iso=expires_at.strftime("%Y-%m-%d %H:%M UTC"),
        attachments=attachments,
    )
    message_id = provider.send_approval_email(email_payload)

    req.sent_at = now
    req.email_message_id = message_id

    db.add(
        AuditLog(
            actor="approval_service",
            event_type="APPROVAL_REQUEST_SENT",
            job_id=job.id,
            metadata_json={
                "approval_request_id": req.id,
                "artifact_id": artifact.id,
                "snapshot_hash": snapshot[:12],
                "email_provider": provider.name,
                "email_message_id": message_id,
            },
        )
    )
    db.commit()
    db.refresh(req)

    # Transition state deterministically (allows re-issuing from PENDING_APPROVAL).
    transition_job_state(
        db,
        job,
        JobState.PENDING_APPROVAL,
        actor="approval_service",
        reason=f"Approval request #{req.id} sent via {provider.name}",
        metadata={"approval_request_id": req.id},
    )

    return req, raw_token


def validate_approval_token(
    db: Session,
    raw_token: str,
) -> tuple[ApprovalRequest, Job, TailoredArtifact | None]:
    """Deterministically validate a token without consuming or mutating anything."""
    if not raw_token or not raw_token.strip():
        raise ApprovalError("Missing approval token.", status_code=400)

    req = (
        db.query(ApprovalRequest)
        .filter(ApprovalRequest.token_hash == hash_token(raw_token))
        .first()
    )
    if req is None:
        raise ApprovalError("Invalid approval token.", status_code=404)

    if req.status == "SUPERSEDED":
        raise ApprovalError(
            "This approval link was superseded by a newer request. Use the latest email.",
            status_code=409,
        )

    if req.used_at is not None or req.status in ("APPROVED", "REJECTED"):
        raise ApprovalError(
            "This approval token has already been used.",
            status_code=409,
        )

    if req.status != "PENDING":
        raise ApprovalError(f"Approval request is no longer active ({req.status}).", status_code=409)

    now = datetime.now(timezone.utc)
    if _as_utc(req.expires_at) <= now:
        raise ApprovalError(
            "This approval token has expired. Request a fresh approval email.",
            status_code=410,
        )

    job = db.query(Job).filter(Job.id == req.job_id).first()
    if job is None:
        raise ApprovalError("Associated job no longer exists.", status_code=404)

    artifact = _latest_artifact(db, job.id)
    current_snapshot = compute_snapshot_hash(job, artifact)
    if not secrets.compare_digest(current_snapshot, req.snapshot_hash):
        raise ApprovalError(
            "Application data or resume version changed after this approval email was sent. "
            "Fresh approval is required.",
            status_code=409,
        )

    return req, job, artifact


def decide_approval(
    db: Session,
    raw_token: str,
    action: str,
    *,
    actor: str,
    decision_ip: str = "",
) -> tuple[ApprovalRequest, Job]:
    """Atomically validate and apply an explicit user Approve or Reject decision.

    IMPORTANT: Does NOT submit any application in Phase 5.
    """
    normalized = (action or "").strip().lower()
    if normalized not in ("approve", "reject"):
        raise ApprovalError("Action must be 'approve' or 'reject'.", status_code=400)

    req, job, artifact = validate_approval_token(db, raw_token)
    now = datetime.now(timezone.utc)

    req.used_at = now
    req.decision_ip = (decision_ip or "")[:64]
    if normalized == "approve":
        req.status = "APPROVED"
        target_state = JobState.APPROVED
        event_type = "APPROVAL_GRANTED"
    else:
        req.status = "REJECTED"
        target_state = JobState.REJECTED
        event_type = "APPROVAL_REJECTED"

    db.add(
        AuditLog(
            actor=actor,
            event_type=event_type,
            job_id=job.id,
            metadata_json={
                "approval_request_id": req.id,
                "artifact_id": artifact.id if artifact else None,
                "snapshot_hash": req.snapshot_hash[:12],
            },
        )
    )
    db.commit()
    db.refresh(req)

    transition_job_state(
        db,
        job,
        target_state,
        actor=actor,
        reason=f"Explicit authenticated POST decision: {req.status}",
        metadata={"approval_request_id": req.id},
    )
    return req, job
