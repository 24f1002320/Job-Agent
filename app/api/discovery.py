"""API routes for running job discovery, re-scoring matches, and scheduler status."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.profile import get_or_create_default_profile
from app.database import get_db
from app.services.job_discovery import discover_jobs
from app.services.job_matcher import match_all_jobs
from app.services.scheduler import get_scheduler_status

router = APIRouter(prefix="/api", tags=["discovery"])


@router.get("/discovery/status")
def discovery_status() -> dict:
    """Return configured job discovery source and APScheduler status."""
    return get_scheduler_status()


@router.post("/discovery/run")
def run_discovery_now(db: Session = Depends(get_db)) -> dict:
    """Run job discovery from the configured source and score all listings."""
    discovery_result = discover_jobs(db)
    profile = get_or_create_default_profile(db)
    match_result = match_all_jobs(db, profile)
    return {
        "discovery": discovery_result,
        "matching": match_result,
    }


@router.post("/jobs/match-all")
def rematch_all_jobs(db: Session = Depends(get_db)) -> dict:
    """Re-evaluate all jobs against the current candidate profile & min_match_score."""
    profile = get_or_create_default_profile(db)
    return match_all_jobs(db, profile)
