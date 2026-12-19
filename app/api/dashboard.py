"""HTML dashboard page routes and health check."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, joinedload

from app.config import get_settings
from app.database import get_db
from app.models.audit import AuditLog
from app.models.job import Job, JobState

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["pages"])


@router.get("/health")
def health_check() -> dict[str, str]:
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "env": settings.app_env,
        "llm_provider": settings.llm_provider,
        "email_provider": settings.email_provider,
    }


@router.get("/", response_class=HTMLResponse)
def dashboard_page(request: Request) -> HTMLResponse:
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="dashboard.html",
        context={
            "app_name": settings.app_name,
            "states": [s.value for s in JobState],
            "default_min_score": settings.default_min_match_score,
            "llm_provider": settings.llm_provider,
            "email_provider": settings.email_provider,
        },
    )


@router.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_detail_page(
    job_id: int,
    request: Request,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    job = (
        db.query(Job)
        .options(
            joinedload(Job.matches),
            joinedload(Job.applications),
            joinedload(Job.audit_logs),
        )
        .filter(Job.id == job_id)
        .first()
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    latest_match = max(job.matches, key=lambda m: m.evaluated_at) if job.matches else None
    latest_app = (
        max(job.applications, key=lambda a: a.updated_at) if job.applications else None
    )
    audit_events = sorted(job.audit_logs, key=lambda a: a.created_at, reverse=True)
    # AuditLog imported to keep typing/intent explicit for templates.
    assert all(isinstance(e, AuditLog) for e in audit_events)

    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="job_detail.html",
        context={
            "app_name": settings.app_name,
            "job": job,
            "match": latest_match,
            "application": latest_app,
            "audit_events": audit_events,
        },
    )
