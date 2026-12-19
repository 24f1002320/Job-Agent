"""FastAPI application entrypoint for CareerPilot AI."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import applications, approvals, artifacts, dashboard, discovery, jobs, profile
from app.config import get_settings
from app.database import SessionLocal, init_db
from app.services.scheduler import start_scheduler, stop_scheduler
from app.services.seed_data import seed_demo_data

STATIC_DIR = Path(__file__).resolve().parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    settings.ensure_storage_dirs()
    init_db()

    if settings.seed_demo_data:
        db = SessionLocal()
        try:
            seed_demo_data(db)
        finally:
            db.close()

    start_scheduler()
    try:
        yield
    finally:
        stop_scheduler()


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        description="Human-in-the-loop AI job application assistant.",
        version="1.0.0",
        lifespan=lifespan,
    )

    @application.middleware("http")
    async def _security_headers(request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        # Prevent approval URL tokens (?token=...) from leaking via Referer headers.
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    application.include_router(dashboard.router)
    application.include_router(jobs.router)
    application.include_router(profile.router)
    application.include_router(discovery.router)
    application.include_router(artifacts.router)
    application.include_router(approvals.router)
    application.include_router(applications.router)
    return application


app = create_app()
