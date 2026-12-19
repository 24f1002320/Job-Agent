"""FastAPI application entrypoint for CareerPilot AI."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import dashboard, jobs, profile
from app.config import get_settings
from app.database import SessionLocal, init_db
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

    yield


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        description="Human-in-the-loop AI job application assistant.",
        version="0.2.0",
        lifespan=lifespan,
    )

    if STATIC_DIR.exists():
        application.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    application.include_router(dashboard.router)
    application.include_router(jobs.router)
    application.include_router(profile.router)
    return application


app = create_app()
