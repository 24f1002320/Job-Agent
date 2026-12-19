"""Deterministic application lifecycle state machine.

Every job state transition MUST pass through `transition_job_state`.
AI/LLM outputs may never bypass this validator.
"""

from sqlalchemy.orm import Session

from app.models.audit import AuditLog
from app.models.job import Job, JobState


class InvalidStateTransitionError(ValueError):
    """Raised when a requested job state transition is not permitted."""


ALLOWED_TRANSITIONS: dict[JobState, frozenset[JobState]] = {
    JobState.DISCOVERED: frozenset({JobState.SHORTLISTED, JobState.REJECTED}),
    JobState.SHORTLISTED: frozenset({JobState.RESUME_GENERATED, JobState.REJECTED}),
    JobState.RESUME_GENERATED: frozenset({JobState.PENDING_APPROVAL, JobState.REJECTED}),
    JobState.PENDING_APPROVAL: frozenset(
        {
            JobState.APPROVED,
            JobState.REJECTED,
            JobState.PENDING_APPROVAL,  # Re-issue after data change invalidates old token
        }
    ),
    JobState.APPROVED: frozenset({JobState.SUBMITTING, JobState.REJECTED}),
    JobState.SUBMITTING: frozenset(
        {
            JobState.APPLIED,
            JobState.MANUAL_ACTION_REQUIRED,
            JobState.FAILED,
        }
    ),
    JobState.MANUAL_ACTION_REQUIRED: frozenset(
        {
            JobState.SUBMITTING,
            JobState.APPLIED,
            JobState.FAILED,
            JobState.REJECTED,
        }
    ),
    JobState.FAILED: frozenset(
        {
            JobState.PENDING_APPROVAL,
            JobState.SUBMITTING,
            JobState.REJECTED,
        }
    ),
    JobState.REJECTED: frozenset(),
    JobState.APPLIED: frozenset(),
}


def can_transition(current: str | JobState, target: str | JobState) -> bool:
    """Return True if transitioning from `current` to `target` is permitted."""
    try:
        cur_state = JobState(current)
        tgt_state = JobState(target)
    except ValueError:
        return False
    return tgt_state in ALLOWED_TRANSITIONS.get(cur_state, frozenset())


def transition_job_state(
    db: Session,
    job: Job,
    target_state: JobState | str,
    *,
    actor: str = "system",
    reason: str = "",
    metadata: dict | None = None,
    application_id: int | None = None,
) -> Job:
    """Validate and apply a job state transition while writing an audit log entry."""
    cur_state = JobState(job.state)
    tgt_state = JobState(target_state)

    if tgt_state not in ALLOWED_TRANSITIONS.get(cur_state, frozenset()):
        raise InvalidStateTransitionError(
            f"Transition from {cur_state.value} to {tgt_state.value} is not allowed."
        )

    job.state = tgt_state.value
    log_meta = dict(metadata or {})
    if reason:
        log_meta["reason"] = reason

    audit = AuditLog(
        actor=actor,
        event_type="STATE_TRANSITION",
        job_id=job.id,
        application_id=application_id,
        from_state=cur_state.value,
        to_state=tgt_state.value,
        metadata_json=log_meta,
    )
    db.add(audit)
    db.commit()
    db.refresh(job)
    return job
