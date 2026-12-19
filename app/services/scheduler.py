"""APScheduler integration for scheduled daily job discovery and matching."""

from __future__ import annotations

import logging

from apscheduler.schedulers.background import BackgroundScheduler

from app.api.profile import get_or_create_default_profile
from app.config import get_settings
from app.database import SessionLocal
from app.services.job_discovery import discover_jobs
from app.services.job_matcher import match_all_jobs

logger = logging.getLogger(__name__)

_scheduler: BackgroundScheduler | None = None


def run_scheduled_discovery_job() -> None:
    """Execute one discovery + matching cycle inside an isolated DB session."""
    db = SessionLocal()
    try:
        discovery_summary = discover_jobs(db)
        profile = get_or_create_default_profile(db)
        match_summary = match_all_jobs(db, profile)
        logger.info("Scheduled discovery finished: %s | %s", discovery_summary, match_summary)
    except Exception:
        logger.exception("Scheduled discovery job failed")
    finally:
        db.close()


def start_scheduler() -> None:
    """Start the background scheduler if enabled via configuration."""
    global _scheduler
    settings = get_settings()
    if not settings.scheduler_enabled:
        return
    if _scheduler is not None and _scheduler.running:
        return

    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(
        run_scheduled_discovery_job,
        trigger="interval",
        hours=max(1, settings.discovery_interval_hours),
        id="daily_job_discovery",
        replace_existing=True,
    )
    _scheduler.start()


def stop_scheduler() -> None:
    """Gracefully stop the background scheduler if running."""
    global _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    _scheduler = None


def get_scheduler_status() -> dict:
    settings = get_settings()
    running = bool(_scheduler is not None and _scheduler.running)
    next_run = None
    if running and _scheduler is not None:
        job = _scheduler.get_job("daily_job_discovery")
        if job and job.next_run_time:
            next_run = job.next_run_time.isoformat()
    return {
        "scheduler_enabled": settings.scheduler_enabled,
        "scheduler_running": running,
        "interval_hours": settings.discovery_interval_hours,
        "job_source_provider": settings.job_source_provider,
        "next_run_utc": next_run,
    }
