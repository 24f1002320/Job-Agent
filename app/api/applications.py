"""REST API routes for submitting approved applications and tracking history."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.approval import Application
from app.models.job import Job
from app.services.application_agent import SubmissionBlockedError, submit_approved_job

router = APIRouter(prefix="/api", tags=["applications"])


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    approval_request_id: int | None = None
    submission_method: str
    status: str
    confirmation_id: str | None = None
    confirmation_evidence: str = ""
    error_message: str = ""
    attempt_count: int = 1
    submitted_at: str | None = None


def _to_out(a: Application) -> ApplicationOut:
    return ApplicationOut(
        id=a.id,
        job_id=a.job_id,
        approval_request_id=a.approval_request_id,
        submission_method=a.submission_method,
        status=a.status,
        confirmation_id=a.confirmation_id,
        confirmation_evidence=a.confirmation_evidence or "",
        error_message=a.error_message or "",
        attempt_count=a.attempt_count,
        submitted_at=a.submitted_at.isoformat() if a.submitted_at else None,
    )


@router.post("/jobs/{job_id}/submit", response_model=ApplicationOut)
def submit_job(job_id: int, db: Session = Depends(get_db)) -> ApplicationOut:
    """Submit a job application ONLY after deterministic approval verification."""
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    try:
        app_record = submit_approved_job(db, job, actor="application_agent")
    except SubmissionBlockedError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return _to_out(app_record)


@router.get("/applications", response_model=list[ApplicationOut])
def list_applications(db: Session = Depends(get_db)) -> list[ApplicationOut]:
    rows = db.query(Application).order_by(Application.updated_at.desc()).all()
    return [_to_out(r) for r in rows]
