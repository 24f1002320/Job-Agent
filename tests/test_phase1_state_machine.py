"""Unit tests for the deterministic 10-state machine and audit logging."""

import pytest

from app.models.audit import AuditLog
from app.models.job import Job, JobState
from app.services.seed_data import compute_dedup_hash
from app.services.state_machine import (
    InvalidStateTransitionError,
    can_transition,
    transition_job_state,
)


def _make_job(db_session, state: JobState = JobState.DISCOVERED) -> Job:
    job = Job(
        source="test",
        company="Acme Corp",
        title="Backend Engineer",
        location="Remote",
        application_url="https://example.com/jobs/1",
        dedup_hash=compute_dedup_hash("Acme Corp", "Backend Engineer", "Remote", f"https://example.com/{state.value}"),
        state=state.value,
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)
    return job


def test_happy_path_transitions_and_audit_log(db_session):
    job = _make_job(db_session, JobState.DISCOVERED)
    path = [
        JobState.SHORTLISTED,
        JobState.RESUME_GENERATED,
        JobState.PENDING_APPROVAL,
        JobState.APPROVED,
        JobState.SUBMITTING,
        JobState.APPLIED,
    ]
    for next_state in path:
        transition_job_state(db_session, job, next_state, actor="test", reason="step")
        assert job.state == next_state.value

    logs = db_session.query(AuditLog).filter(AuditLog.job_id == job.id).all()
    assert len(logs) == len(path)
    assert logs[-1].from_state == JobState.SUBMITTING.value
    assert logs[-1].to_state == JobState.APPLIED.value


def test_cannot_skip_directly_from_discovered_to_applied(db_session):
    job = _make_job(db_session, JobState.DISCOVERED)
    assert not can_transition(JobState.DISCOVERED, JobState.APPLIED)
    with pytest.raises(InvalidStateTransitionError):
        transition_job_state(db_session, job, JobState.APPLIED)
    assert job.state == JobState.DISCOVERED.value


def test_cannot_submit_without_approval(db_session):
    job = _make_job(db_session, JobState.PENDING_APPROVAL)
    with pytest.raises(InvalidStateTransitionError):
        transition_job_state(db_session, job, JobState.SUBMITTING)


def test_terminal_states_cannot_transition(db_session):
    applied_job = _make_job(db_session, JobState.APPLIED)
    rejected_job = _make_job(db_session, JobState.REJECTED)

    with pytest.raises(InvalidStateTransitionError):
        transition_job_state(db_session, applied_job, JobState.FAILED)
    with pytest.raises(InvalidStateTransitionError):
        transition_job_state(db_session, rejected_job, JobState.SHORTLISTED)


def test_pending_approval_can_reissue_on_data_change(db_session):
    job = _make_job(db_session, JobState.PENDING_APPROVAL)
    transition_job_state(
        db_session, job, JobState.PENDING_APPROVAL, actor="system", reason="data_changed"
    )
    assert job.state == JobState.PENDING_APPROVAL.value
