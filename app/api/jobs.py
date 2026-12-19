"""REST API endpoints for jobs, dashboard stats, and safe state inspection."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.models.job import Job, JobState
from app.schemas.job import (
    ApplicationSummary,
    DashboardStats,
    JobDetail,
    JobListItem,
    JobMatchSummary,
    StateTransitionRequest,
)
from app.services.state_machine import InvalidStateTransitionError, transition_job_state

router = APIRouter(prefix="/api", tags=["jobs"])

# Security guard: approval and applied confirmation cannot be triggered via generic endpoint.
PROTECTED_TARGET_STATES = frozenset({JobState.APPROVED, JobState.SUBMITTING, JobState.APPLIED})


def _latest_match(job: Job):
    if not job.matches:
        return None
    return max(job.matches, key=lambda m: m.evaluated_at)


def _latest_application(job: Job):
    if not job.applications:
        return None
    return max(job.applications, key=lambda a: a.updated_at)


def _to_list_item(job: Job) -> JobListItem:
    match = _latest_match(job)
    latest_app = _latest_application(job)
    return JobListItem(
        id=job.id,
        company=job.company,
        title=job.title,
        location=job.location,
        employment_type=job.employment_type,
        source=job.source,
        state=job.state,
        application_url=job.application_url,
        posted_at=job.posted_at,
        discovered_at=job.discovered_at,
        score_total=match.score_total if match else None,
        eligibility_passed=match.eligibility_passed if match else None,
        error_message=latest_app.error_message if latest_app and latest_app.error_message else None,
    )


@router.get("/stats", response_model=DashboardStats)
def get_dashboard_stats(db: Session = Depends(get_db)) -> DashboardStats:
    """Return counts of jobs grouped by lifecycle state."""
    jobs = db.query(Job.state).all()
    by_state: dict[str, int] = {state.value: 0 for state in JobState}
    for (state_value,) in jobs:
        by_state[state_value] = by_state.get(state_value, 0) + 1

    return DashboardStats(
        total_jobs=len(jobs),
        pending_approval=by_state[JobState.PENDING_APPROVAL.value],
        applied=by_state[JobState.APPLIED.value],
        manual_action_required=by_state[JobState.MANUAL_ACTION_REQUIRED.value],
        failed=by_state[JobState.FAILED.value],
        by_state=by_state,
    )


@router.get("/jobs", response_model=list[JobListItem])
def list_jobs(
    q: str = Query(default="", description="Search company, title, location, or description"),
    state: str = Query(default="", description="Filter by exact JobState"),
    min_score: int | None = Query(default=None, ge=0, le=100),
    eligible_only: bool = Query(default=False),
    sort: str = Query(default="score_desc", pattern="^(score_desc|score_asc|newest|company)$"),
    db: Session = Depends(get_db),
) -> list[JobListItem]:
    """List jobs with search, filtering, and sorting."""
    query = db.query(Job).options(
        joinedload(Job.matches),
        joinedload(Job.applications),
    )

    if state:
        try:
            validated_state = JobState(state).value
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid state: {state}") from exc
        query = query.filter(Job.state == validated_state)

    jobs = query.all()

    term = q.strip().lower()
    items: list[JobListItem] = []
    for job in jobs:
        if term:
            haystack = " ".join(
                [job.company, job.title, job.location, job.description, job.requirements_text]
            ).lower()
            if term not in haystack:
                continue

        item = _to_list_item(job)
        if min_score is not None and (item.score_total is None or item.score_total < min_score):
            continue
        if eligible_only and item.eligibility_passed is not True:
            continue
        items.append(item)

    if sort == "score_desc":
        items.sort(key=lambda x: (x.score_total is not None, x.score_total or -1), reverse=True)
    elif sort == "score_asc":
        items.sort(key=lambda x: (x.score_total is None, x.score_total or 999))
    elif sort == "company":
        items.sort(key=lambda x: x.company.lower())
    else:  # newest
        items.sort(key=lambda x: x.discovered_at, reverse=True)

    return items


@router.get("/jobs/{job_id}", response_model=JobDetail)
def get_job_detail(job_id: int, db: Session = Depends(get_db)) -> JobDetail:
    """Return full job detail including latest match analysis and application record."""
    job = (
        db.query(Job)
        .options(joinedload(Job.matches), joinedload(Job.applications))
        .filter(Job.id == job_id)
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    base = _to_list_item(job)
    match = _latest_match(job)
    latest_app = _latest_application(job)
    return JobDetail(
        **base.model_dump(),
        description=job.description,
        requirements_text=job.requirements_text,
        mandatory_requirements_json=job.mandatory_requirements_json or [],
        match=JobMatchSummary.model_validate(match) if match else None,
        latest_application=(
            ApplicationSummary.model_validate(latest_app) if latest_app else None
        ),
    )


@router.post("/jobs/{job_id}/transition", response_model=JobDetail)
def transition_job(
    job_id: int,
    payload: StateTransitionRequest,
    db: Session = Depends(get_db),
) -> JobDetail:
    """Apply a non-protected deterministic state transition.

    Approval, submission, and applied states cannot be set through this endpoint;
    they require the verified approval/submission workflows (Phases 5-6).
    """
    if payload.target_state in PROTECTED_TARGET_STATES:
        raise HTTPException(
            status_code=403,
            detail=(
                f"State {payload.target_state.value} cannot be set directly. "
                "Verified approval and submission workflows are required."
            ),
        )

    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    try:
        transition_job_state(
            db,
            job,
            payload.target_state,
            actor="user",
            reason=payload.reason,
        )
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    return get_job_detail(job_id, db)
