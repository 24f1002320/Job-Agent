"""Profile & master resume upload API and HTML page routes."""

from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.audit import AuditLog
from app.models.user import MasterResume, User, UserProfile
from app.schemas.profile import (
    MasterResumeOut,
    ProfileOut,
    ProfileUpdate,
    ResumeUploadResponse,
)
from app.services.resume_parser import (
    ResumeValidationError,
    compute_sha256,
    extract_resume_text,
    parse_resume_to_profile,
    sanitize_filename,
    validate_resume_upload,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["profile"])


def get_or_create_default_profile(db: Session) -> UserProfile:
    """Return the active local user profile, creating a demo one if absent."""
    user = db.query(User).order_by(User.id.asc()).first()
    if user is None:
        user = User(
            email="demo@careerpilot.local",
            password_hash="DEMO_NO_LOGIN_CONFIGURED",
        )
        db.add(user)
        db.flush()

    profile = db.query(UserProfile).filter(UserProfile.user_id == user.id).first()
    if profile is None:
        settings = get_settings()
        profile = UserProfile(
            user_id=user.id,
            full_name="Demo Candidate",
            min_match_score=settings.default_min_match_score,
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


def _resume_to_out(resume: MasterResume) -> MasterResumeOut:
    preview = (resume.raw_text or "")[:1500]
    return MasterResumeOut(
        id=resume.id,
        original_filename=resume.original_filename,
        file_type=resume.file_type,
        content_hash=resume.content_hash,
        is_active=resume.is_active,
        uploaded_at=resume.uploaded_at,
        raw_text_preview=preview,
    )


def _profile_to_out(db: Session, profile: UserProfile) -> ProfileOut:
    active = (
        db.query(MasterResume)
        .filter(MasterResume.profile_id == profile.id, MasterResume.is_active.is_(True))
        .order_by(MasterResume.uploaded_at.desc())
        .first()
    )
    return ProfileOut(
        id=profile.id,
        user_id=profile.user_id,
        full_name=profile.full_name,
        phone=profile.phone,
        location=profile.location,
        summary=profile.summary,
        education_json=profile.education_json or [],
        experience_json=profile.experience_json or [],
        projects_json=profile.projects_json or [],
        skills_json=profile.skills_json or [],
        target_roles_json=profile.target_roles_json or [],
        preferred_locations_json=profile.preferred_locations_json or [],
        expected_salary_min=profile.expected_salary_min,
        expected_salary_max=profile.expected_salary_max,
        experience_level=profile.experience_level,
        employment_type=profile.employment_type,
        min_match_score=profile.min_match_score,
        updated_at=profile.updated_at,
        active_resume=_resume_to_out(active) if active else None,
    )


@router.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request) -> HTMLResponse:
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="profile.html",
        context={"app_name": settings.app_name},
    )


@router.get("/api/profile", response_model=ProfileOut)
def get_profile(db: Session = Depends(get_db)) -> ProfileOut:
    profile = get_or_create_default_profile(db)
    return _profile_to_out(db, profile)


@router.put("/api/profile", response_model=ProfileOut)
def update_profile(
    payload: ProfileUpdate,
    db: Session = Depends(get_db),
) -> ProfileOut:
    if (
        payload.expected_salary_min is not None
        and payload.expected_salary_max is not None
        and payload.expected_salary_min > payload.expected_salary_max
    ):
        raise HTTPException(
            status_code=400,
            detail="Minimum expected salary cannot exceed maximum expected salary.",
        )

    profile = get_or_create_default_profile(db)
    for field, value in payload.model_dump().items():
        setattr(profile, field, value)

    db.add(
        AuditLog(
            actor="user",
            event_type="PROFILE_UPDATED",
            metadata_json={"skills_count": len(payload.skills_json)},
        )
    )
    db.commit()
    db.refresh(profile)
    return _profile_to_out(db, profile)


@router.post("/api/profile/resume", response_model=ResumeUploadResponse)
async def upload_master_resume(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> ResumeUploadResponse:
    content = await file.read()
    safe_name = sanitize_filename(file.filename or "resume")

    try:
        ext = validate_resume_upload(safe_name, content)
    except ResumeValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    settings = get_settings()
    dest_dir = settings.storage_path / "master_resumes"
    dest_dir.mkdir(parents=True, exist_ok=True)
    stored_filename = f"{uuid4().hex}{ext}"
    stored_path = dest_dir / stored_filename
    stored_path.write_bytes(content)

    try:
        raw_text = extract_resume_text(stored_path, ext)
    except Exception as exc:
        stored_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400, detail=f"Could not extract text from uploaded file: {exc}"
        ) from exc

    if not raw_text.strip():
        stored_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=400,
            detail="No selectable text could be extracted from this resume.",
        )

    extracted = parse_resume_to_profile(raw_text)
    profile = get_or_create_default_profile(db)

    # Preserve previous master resumes in history while marking only the newest active.
    db.query(MasterResume).filter(
        MasterResume.profile_id == profile.id, MasterResume.is_active.is_(True)
    ).update({"is_active": False})

    resume = MasterResume(
        profile_id=profile.id,
        original_filename=safe_name,
        file_path=str(stored_path),
        file_type=ext.lstrip("."),
        content_hash=compute_sha256(content),
        raw_text=raw_text,
        is_active=True,
    )
    db.add(resume)

    # Update structured resume fields without wiping job search preferences.
    if extracted["full_name"]:
        profile.full_name = extracted["full_name"]
    if extracted["phone"]:
        profile.phone = extracted["phone"]
    if extracted["location"]:
        profile.location = extracted["location"]
    if extracted["summary"]:
        profile.summary = extracted["summary"]
    profile.skills_json = extracted["skills_json"]
    profile.education_json = extracted["education_json"]
    profile.experience_json = extracted["experience_json"]
    profile.projects_json = extracted["projects_json"]

    db.add(
        AuditLog(
            actor="user",
            event_type="MASTER_RESUME_UPLOADED",
            metadata_json={
                "file_type": resume.file_type,
                "content_hash": resume.content_hash[:12],
                "skills_extracted": len(extracted["skills_json"]),
            },
        )
    )
    db.commit()
    db.refresh(resume)
    db.refresh(profile)

    return ResumeUploadResponse(
        resume=_resume_to_out(resume),
        extracted_profile=extracted,
        profile=_profile_to_out(db, profile),
        message="Master resume uploaded and parsed locally. No data was sent to external services.",
    )


@router.get("/api/profile/resumes", response_model=list[MasterResumeOut])
def list_master_resumes(db: Session = Depends(get_db)) -> list[MasterResumeOut]:
    profile = get_or_create_default_profile(db)
    resumes = (
        db.query(MasterResume)
        .filter(MasterResume.profile_id == profile.id)
        .order_by(MasterResume.uploaded_at.desc())
        .all()
    )
    return [_resume_to_out(r) for r in resumes]


@router.get("/api/profile/resumes/{resume_id}/download")
def download_master_resume(resume_id: int, db: Session = Depends(get_db)):
    profile = get_or_create_default_profile(db)
    resume = (
        db.query(MasterResume)
        .filter(MasterResume.id == resume_id, MasterResume.profile_id == profile.id)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=404, detail="Resume not found")

    path = Path(resume.file_path).resolve()
    storage_root = get_settings().storage_path.resolve()
    if storage_root not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="Stored resume file not found")

    media_type = (
        "application/pdf"
        if resume.file_type == "pdf"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    return FileResponse(path=str(path), media_type=media_type, filename=resume.original_filename)
