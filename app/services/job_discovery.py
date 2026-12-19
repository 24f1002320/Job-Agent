"""Job Discovery Agent with permitted source connectors, deduplication, and expiry filtering.

Security:
- Only uses explicitly authorized APIs/feeds or local mock fixtures.
- External job descriptions are treated strictly as untrusted data, never instructions.
- Deduplicates using a SHA-256 hash of normalized (company, title, location, URL).
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.audit import AuditLog
from app.models.job import Job, JobState
from app.services.seed_data import compute_dedup_hash

CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _sanitize_untrusted_text(value: str, max_len: int = 12000) -> str:
    """Strip control characters and bound length of untrusted external text."""
    cleaned = CONTROL_CHARS_RE.sub("", str(value or "")).strip()
    return cleaned[:max_len]


@dataclass
class RawJobListing:
    external_id: str | None
    source: str
    company: str
    title: str
    location: str
    employment_type: str
    description: str
    requirements_text: str
    mandatory_requirements: list[str] = field(default_factory=list)
    application_url: str = ""
    posted_at: datetime | None = None
    expires_at: datetime | None = None


class JobSourceProvider(ABC):
    """Abstract interface for permitted job sources."""

    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def fetch_jobs(self) -> list[RawJobListing]: ...


class MockJobProvider(JobSourceProvider):
    """Loads sample jobs from a local JSON file (zero network calls)."""

    def __init__(self, json_path: Path | None = None) -> None:
        settings = get_settings()
        self._path = json_path or Path(settings.mock_jobs_file)

    @property
    def name(self) -> str:
        return "mock_feed"

    def fetch_jobs(self) -> list[RawJobListing]:
        if not self._path.exists():
            return []
        raw_items = json.loads(self._path.read_text(encoding="utf-8"))
        now = datetime.now(timezone.utc)
        listings: list[RawJobListing] = []
        for item in raw_items:
            posted_at = (
                now - timedelta(days=int(item["days_ago_posted"]))
                if "days_ago_posted" in item
                else None
            )
            expires_at = (
                now + timedelta(days=int(item["days_until_expiry"]))
                if "days_until_expiry" in item
                else None
            )
            listings.append(
                RawJobListing(
                    external_id=item.get("external_id"),
                    source=item.get("source", self.name),
                    company=_sanitize_untrusted_text(item.get("company", ""), 200),
                    title=_sanitize_untrusted_text(item.get("title", ""), 255),
                    location=_sanitize_untrusted_text(item.get("location", "Remote"), 200),
                    employment_type=_sanitize_untrusted_text(
                        item.get("employment_type", "full_time"), 50
                    ),
                    description=_sanitize_untrusted_text(item.get("description", "")),
                    requirements_text=_sanitize_untrusted_text(item.get("requirements_text", "")),
                    mandatory_requirements=[
                        _sanitize_untrusted_text(r, 200)
                        for r in item.get("mandatory_requirements", [])
                    ],
                    application_url=_sanitize_untrusted_text(item.get("application_url", ""), 1000),
                    posted_at=posted_at,
                    expires_at=expires_at,
                )
            )
        return listings


class AuthorizedFeedProvider(JobSourceProvider):
    """Fetches jobs from a configured authorized public JSON feed URL."""

    def __init__(self, feed_url: str) -> None:
        self._feed_url = feed_url.strip()

    @property
    def name(self) -> str:
        return "authorized_feed"

    def fetch_jobs(self) -> list[RawJobListing]:
        if not self._feed_url:
            return []
        response = httpx.get(self._feed_url, timeout=15.0)
        response.raise_for_status()
        payload = response.json()
        items = payload if isinstance(payload, list) else payload.get("jobs", [])
        listings: list[RawJobListing] = []
        for item in items:
            expires_at = None
            if item.get("expires_at"):
                expires_at = datetime.fromisoformat(str(item["expires_at"]).replace("Z", "+00:00"))
            posted_at = None
            if item.get("posted_at"):
                posted_at = datetime.fromisoformat(str(item["posted_at"]).replace("Z", "+00:00"))
            listings.append(
                RawJobListing(
                    external_id=item.get("id") or item.get("external_id"),
                    source=self.name,
                    company=_sanitize_untrusted_text(item.get("company", ""), 200),
                    title=_sanitize_untrusted_text(item.get("title", ""), 255),
                    location=_sanitize_untrusted_text(item.get("location", "Remote"), 200),
                    employment_type=_sanitize_untrusted_text(
                        item.get("employment_type", "full_time"), 50
                    ),
                    description=_sanitize_untrusted_text(item.get("description", "")),
                    requirements_text=_sanitize_untrusted_text(item.get("requirements_text", "")),
                    mandatory_requirements=[
                        _sanitize_untrusted_text(r, 200)
                        for r in item.get("mandatory_requirements", [])
                    ],
                    application_url=_sanitize_untrusted_text(item.get("application_url", ""), 1000),
                    posted_at=posted_at,
                    expires_at=expires_at,
                )
            )
        return listings


def build_configured_provider() -> JobSourceProvider:
    """Instantiate the configured job source provider."""
    settings = get_settings()
    if settings.job_source_provider == "authorized_feed" and settings.authorized_feed_url:
        return AuthorizedFeedProvider(settings.authorized_feed_url)
    return MockJobProvider()


def discover_jobs(
    db: Session,
    provider: JobSourceProvider | None = None,
) -> dict[str, int | str]:
    """Run job discovery, filter expired listings, and deduplicate before inserting."""
    active_provider = provider or build_configured_provider()
    listings = active_provider.fetch_jobs()
    now = datetime.now(timezone.utc)

    inserted = 0
    duplicates_skipped = 0
    expired_skipped = 0
    seen_hashes: set[str] = {
        h for (h,) in db.query(Job.dedup_hash).all()
    }

    for item in listings:
        if not item.company or not item.title or not item.application_url:
            continue
        url_lower = item.application_url.strip().lower()
        if not (url_lower.startswith("https://") or url_lower.startswith("http://")):
            continue

        if item.expires_at is not None:
            exp = item.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp < now:
                expired_skipped += 1
                continue

        dedup_hash = compute_dedup_hash(
            item.company, item.title, item.location, item.application_url
        )
        if dedup_hash in seen_hashes:
            duplicates_skipped += 1
            continue

        seen_hashes.add(dedup_hash)
        job = Job(
            external_id=item.external_id,
            source=item.source,
            company=item.company,
            title=item.title,
            location=item.location,
            employment_type=item.employment_type,
            description=item.description,
            requirements_text=item.requirements_text,
            mandatory_requirements_json=item.mandatory_requirements,
            application_url=item.application_url,
            dedup_hash=dedup_hash,
            state=JobState.DISCOVERED.value,
            posted_at=item.posted_at,
            expires_at=item.expires_at,
        )
        db.add(job)
        db.flush()

        db.add(
            AuditLog(
                actor="discovery_agent",
                event_type="JOB_DISCOVERED",
                job_id=job.id,
                from_state=None,
                to_state=JobState.DISCOVERED.value,
                metadata_json={"source": item.source},
            )
        )
        inserted += 1

    db.commit()
    return {
        "provider": active_provider.name,
        "fetched": len(listings),
        "inserted": inserted,
        "duplicates_skipped": duplicates_skipped,
        "expired_skipped": expired_skipped,
    }
