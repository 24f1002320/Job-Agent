"""Application Submission Agent with strict approval guards and duplicate prevention.

Safety invariants:
- Default mode is SUBMITTER_MODE=mock (no real external submission).
- NEVER submits unless deterministic backend checks confirm:
  1. Job is APPROVED (or valid retry from FAILED / MANUAL_ACTION_REQUIRED).
  2. An ApprovalRequest exists with status == 'APPROVED' and used_at IS NOT NULL.
  3. Recomputed snapshot_hash matches approval_req.snapshot_hash exactly.
  4. No active/completed Application already exists for this job (no duplicates).
- Stops immediately and sets MANUAL_ACTION_REQUIRED on CAPTCHA, consent prompts,
  unfamiliar questions, or unsupported forms.
- Records APPLIED ONLY when confirmation evidence is present.
"""

from __future__ import annotations

import secrets
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.approval import Application, ApprovalRequest
from app.models.artifact import TailoredArtifact
from app.models.audit import AuditLog
from app.models.job import Job, JobState
from app.services.approval_service import compute_snapshot_hash
from app.services.state_machine import transition_job_state


class SubmissionBlockedError(Exception):
    """Raised when deterministic pre-submission guards reject an attempt."""

    def __init__(self, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass
class SubmissionOutcome:
    status: str  # APPLIED | MANUAL_ACTION_REQUIRED | FAILED
    confirmation_id: str | None = None
    confirmation_evidence: str = ""
    error_message: str = ""
    screenshot_path: str | None = None


class SubmissionProvider(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def submit(self, job: Job, artifact: TailoredArtifact | None) -> SubmissionOutcome: ...


class MockSubmissionProvider(SubmissionProvider):
    """Safe local mock submitter for testing full approval-to-applied flow."""

    @property
    def name(self) -> str:
        return "mock"

    def submit(self, job: Job, artifact: TailoredArtifact | None) -> SubmissionOutcome:
        text_blob = f"{job.description or ''} {job.requirements_text or ''} {job.application_url or ''}".upper()
        if "[CAPTCHA]" in text_blob:
            return SubmissionOutcome(
                status=JobState.MANUAL_ACTION_REQUIRED.value,
                error_message="CAPTCHA detected on application form. Complete manually.",
            )
        if "[CONSENT_REQUIRED]" in text_blob:
            return SubmissionOutcome(
                status=JobState.MANUAL_ACTION_REQUIRED.value,
                error_message="Additional legal consent checkbox encountered. Manual review required.",
            )
        if "[UNKNOWN_QUESTION]" in text_blob:
            return SubmissionOutcome(
                status=JobState.MANUAL_ACTION_REQUIRED.value,
                error_message="Unfamiliar screening question encountered. Never guessing answers.",
            )
        if "[SIMULATE_ERROR]" in text_blob:
            return SubmissionOutcome(
                status=JobState.FAILED.value,
                error_message="Simulated transient submission endpoint error (HTTP 503).",
            )

        version = artifact.version if artifact else 0
        conf_id = f"MOCK-CP-{job.id}-{uuid4().hex[:8].upper()}"
        return SubmissionOutcome(
            status=JobState.APPLIED.value,
            confirmation_id=conf_id,
            confirmation_evidence=(
                f"Mock submission confirmed for {job.company} — {job.title} "
                f"(resume v{version})."
            ),
        )


class OfficialAPISubmissionProvider(SubmissionProvider):
    """Stub for permitted official ATS partner APIs (e.g., Greenhouse/Lever)."""

    @property
    def name(self) -> str:
        return "official_api"

    def submit(self, job: Job, _artifact: TailoredArtifact | None) -> SubmissionOutcome:
        return SubmissionOutcome(
            status=JobState.MANUAL_ACTION_REQUIRED.value,
            error_message=(
                f"No official API integration configured for {job.company}. "
                "Please apply manually using the posting URL."
            ),
        )


class PlaywrightSubmissionProvider(SubmissionProvider):
    """Permitted browser automation placeholder.

    Lazily imports Playwright only when SUBMITTER_MODE=playwright is explicitly set.
    Never bypasses CAPTCHA or guesses unknown form fields.
    """

    @property
    def name(self) -> str:
        return "playwright"

    def submit(self, job: Job, _artifact: TailoredArtifact | None) -> SubmissionOutcome:
        try:
            import playwright.sync_api  # noqa: F401
        except ImportError:
            return SubmissionOutcome(
                status=JobState.MANUAL_ACTION_REQUIRED.value,
                error_message=(
                    "Playwright is not installed. Install it explicitly or apply manually."
                ),
            )
        return SubmissionOutcome(
            status=JobState.MANUAL_ACTION_REQUIRED.value,
            error_message=(
                f"Site-specific permitted adapter not configured for {job.application_url}. "
                "Stopping safely for manual submission."
            ),
        )


def build_submission_provider() -> SubmissionProvider:
    mode = get_settings().submitter_mode.lower()
    if mode == "official_api":
        return OfficialAPISubmissionProvider()
    if mode == "playwright":
        return PlaywrightSubmissionProvider()
    return MockSubmissionProvider()


def _latest_artifact(db: Session, job_id: int) -> TailoredArtifact | None:
    return (
        db.query(TailoredArtifact)
        .filter(TailoredArtifact.job_id == job_id)
        .order_by(TailoredArtifact.version.desc())
        .first()
    )


def _verify_submission_preconditions(
    db: Session,
    job: Job,
) -> tuple[ApprovalRequest, TailoredArtifact | None]:
    """Run all deterministic approval and duplicate checks before submitting."""
    if job.state == JobState.APPLIED.value:
        raise SubmissionBlockedError("Duplicate submission blocked: job is already APPLIED.", 409)
    if job.state == JobState.SUBMITTING.value:
        raise SubmissionBlockedError("Duplicate submission blocked: job is currently SUBMITTING.", 409)
    if job.state not in (
        JobState.APPROVED.value,
        JobState.MANUAL_ACTION_REQUIRED.value,
        JobState.FAILED.value,
    ):
        raise SubmissionBlockedError(
            f"Submission blocked: job must be APPROVED before submission (current state: {job.state}).",
            409,
        )

    existing_applied = (
        db.query(Application)
        .filter(
            Application.job_id == job.id,
            Application.status.in_([JobState.APPLIED.value, JobState.SUBMITTING.value]),
        )
        .first()
    )
    if existing_applied:
        raise SubmissionBlockedError(
            f"Duplicate submission blocked: existing application #{existing_applied.id} is {existing_applied.status}.",
            409,
        )

    approval = (
        db.query(ApprovalRequest)
        .filter(
            ApprovalRequest.job_id == job.id,
            ApprovalRequest.status == "APPROVED",
            ApprovalRequest.used_at.is_not(None),
        )
        .order_by(ApprovalRequest.used_at.desc())
        .first()
    )
    if approval is None:
        raise SubmissionBlockedError(
            "Submission blocked: no verified APPROVED request exists for this job.",
            403,
        )

    artifact = _latest_artifact(db, job.id)
    current_snapshot = compute_snapshot_hash(job, artifact)
    if not secrets.compare_digest(current_snapshot, approval.snapshot_hash):
        raise SubmissionBlockedError(
            "Submission blocked: job data or tailored resume changed after approval. Fresh approval required.",
            409,
        )

    return approval, artifact


def submit_approved_job(
    db: Session,
    job: Job,
    *,
    provider: SubmissionProvider | None = None,
    actor: str = "application_agent",
) -> Application:
    """Validate approval deterministically, transition to SUBMITTING, and submit safely."""
    approval, artifact = _verify_submission_preconditions(db, job)
    active_provider = provider or build_submission_provider()

    prior_attempts = db.query(Application).filter(Application.job_id == job.id).count()
    app_record = Application(
        job_id=job.id,
        approval_request_id=approval.id,
        submission_method=active_provider.name,
        status=JobState.SUBMITTING.value,
        attempt_count=prior_attempts + 1,
    )
    db.add(app_record)
    db.commit()
    db.refresh(app_record)

    transition_job_state(
        db,
        job,
        JobState.SUBMITTING,
        actor=actor,
        reason=f"Verified approval #{approval.id}; submitting via {active_provider.name}",
        application_id=app_record.id,
    )

    try:
        outcome = active_provider.submit(job, artifact)
    except Exception as exc:
        outcome = SubmissionOutcome(
            status=JobState.FAILED.value,
            error_message=f"Unexpected submission error: {exc}",
        )

    # Hard evidence requirement: never mark APPLIED without confirmation evidence.
    if outcome.status == JobState.APPLIED.value and not (
        outcome.confirmation_id or outcome.confirmation_evidence
    ):
        outcome = SubmissionOutcome(
            status=JobState.FAILED.value,
            error_message="Provider reported APPLIED without confirmation evidence. Refusing to mark applied.",
        )

    app_record.status = outcome.status
    app_record.confirmation_id = outcome.confirmation_id
    app_record.confirmation_evidence = outcome.confirmation_evidence
    app_record.error_message = outcome.error_message
    app_record.screenshot_path = outcome.screenshot_path
    if outcome.status == JobState.APPLIED.value:
        app_record.submitted_at = datetime.now(timezone.utc)

    db.add(
        AuditLog(
            actor=actor,
            event_type="SUBMISSION_RESULT",
            job_id=job.id,
            application_id=app_record.id,
            metadata_json={
                "method": active_provider.name,
                "status": outcome.status,
                "confirmation_id": outcome.confirmation_id,
            },
        )
    )
    db.commit()
    db.refresh(app_record)

    transition_job_state(
        db,
        job,
        JobState(outcome.status),
        actor=actor,
        reason=outcome.confirmation_id or outcome.error_message,
        application_id=app_record.id,
    )
    return app_record
