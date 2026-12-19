"""Pydantic schemas for user profile, job preferences, and master resumes."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MasterResumeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_filename: str
    file_type: str
    content_hash: str
    is_active: bool
    uploaded_at: datetime
    raw_text_preview: str = ""


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    full_name: str = ""
    phone: str = ""
    location: str = ""
    summary: str = ""

    education_json: list[dict] = Field(default_factory=list)
    experience_json: list[dict] = Field(default_factory=list)
    projects_json: list[dict] = Field(default_factory=list)
    skills_json: list[str] = Field(default_factory=list)

    target_roles_json: list[str] = Field(default_factory=list)
    preferred_locations_json: list[str] = Field(default_factory=list)
    expected_salary_min: int | None = None
    expected_salary_max: int | None = None
    experience_level: str = "entry"
    employment_type: str = "full_time"
    min_match_score: int = 70

    updated_at: datetime
    active_resume: MasterResumeOut | None = None


class ProfileUpdate(BaseModel):
    full_name: str = Field(default="", max_length=200)
    phone: str = Field(default="", max_length=50)
    location: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=4000)

    education_json: list[dict] = Field(default_factory=list)
    experience_json: list[dict] = Field(default_factory=list)
    projects_json: list[dict] = Field(default_factory=list)
    skills_json: list[str] = Field(default_factory=list)

    target_roles_json: list[str] = Field(default_factory=list)
    preferred_locations_json: list[str] = Field(default_factory=list)
    expected_salary_min: int | None = Field(default=None, ge=0)
    expected_salary_max: int | None = Field(default=None, ge=0)
    experience_level: str = Field(default="entry", max_length=50)
    employment_type: str = Field(default="full_time", max_length=50)
    min_match_score: int = Field(default=70, ge=0, le=100)


class ResumeUploadResponse(BaseModel):
    resume: MasterResumeOut
    extracted_profile: dict
    profile: ProfileOut
    message: str
