"""Pydantic schemas for jobs, matches, applications, and dashboard summaries."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.job import JobState


class JobMatchSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    score_total: int
    score_breakdown_json: dict = Field(default_factory=dict)
    matching_skills_json: list[str] = Field(default_factory=list)
    missing_skills_json: list[str] = Field(default_factory=list)
    eligibility_passed: bool
    eligibility_notes_json: list[str] = Field(default_factory=list)
    explanation: str


class ApplicationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    submission_method: str
    status: str
    confirmation_id: str | None = None
    confirmation_evidence: str = ""
    error_message: str = ""
    attempt_count: int = 1
    submitted_at: datetime | None = None


class JobListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company: str
    title: str
    location: str
    employment_type: str
    source: str
    state: str
    application_url: str
    posted_at: datetime | None = None
    discovered_at: datetime
    score_total: int | None = None
    eligibility_passed: bool | None = None
    error_message: str | None = None


class JobDetail(JobListItem):
    description: str
    requirements_text: str
    mandatory_requirements_json: list[str] = Field(default_factory=list)
    match: JobMatchSummary | None = None
    latest_application: ApplicationSummary | None = None


class DashboardStats(BaseModel):
    total_jobs: int
    pending_approval: int
    applied: int
    manual_action_required: int
    failed: int
    by_state: dict[str, int]


class StateTransitionRequest(BaseModel):
    target_state: JobState
    reason: str = ""
