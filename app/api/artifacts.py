"""API endpoints for generating, listing, and downloading tailored resumes and cover letters."""

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.profile import get_or_create_default_profile
from app.config import get_settings
from app.database import get_db
from app.models.artifact import TailoredArtifact
from app.models.job import Job
from app.services.resume_tailor import generate_tailored_artifacts

router = APIRouter(prefix="/api", tags=["artifacts"])


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    version: int
    artifact_hash: str
    cover_letter_text: str
    tailoring_diff_json: dict = Field(default_factory=dict)
    resume_docx_url: str
    resume_pdf_url: str
    cover_letter_pdf_url: str


def _to_out(artifact: TailoredArtifact) -> ArtifactOut:
    return ArtifactOut(
        id=artifact.id,
        job_id=artifact.job_id,
        version=artifact.version,
        artifact_hash=artifact.artifact_hash,
        cover_letter_text=artifact.cover_letter_text,
        tailoring_diff_json=artifact.tailoring_diff_json or {},
        resume_docx_url=f"/api/artifacts/{artifact.id}/download/resume_docx",
        resume_pdf_url=f"/api/artifacts/{artifact.id}/download/resume_pdf",
        cover_letter_pdf_url=f"/api/artifacts/{artifact.id}/download/cover_letter_pdf",
    )


@router.post("/jobs/{job_id}/tailor", response_model=ArtifactOut)
def tailor_for_job(job_id: int, db: Session = Depends(get_db)) -> ArtifactOut:
    """Generate a new versioned tailored resume (DOCX + PDF) and cover letter."""
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    profile = get_or_create_default_profile(db)
    artifact = generate_tailored_artifacts(db, job, profile)
    return _to_out(artifact)


@router.get("/jobs/{job_id}/artifacts", response_model=list[ArtifactOut])
def list_job_artifacts(job_id: int, db: Session = Depends(get_db)) -> list[ArtifactOut]:
    artifacts = (
        db.query(TailoredArtifact)
        .filter(TailoredArtifact.job_id == job_id)
        .order_by(TailoredArtifact.version.desc())
        .all()
    )
    return [_to_out(a) for a in artifacts]


@router.get("/artifacts/{artifact_id}/download/{kind}")
def download_artifact(artifact_id: int, kind: str, db: Session = Depends(get_db)):
    artifact = db.query(TailoredArtifact).filter(TailoredArtifact.id == artifact_id).first()
    if not artifact:
        raise HTTPException(status_code=404, detail="Artifact not found")

    mapping = {
        "resume_docx": (
            artifact.docx_path,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"careerpilot_job{artifact.job_id}_resume_v{artifact.version}.docx",
        ),
        "resume_pdf": (
            artifact.pdf_path,
            "application/pdf",
            f"careerpilot_job{artifact.job_id}_resume_v{artifact.version}.pdf",
        ),
        "cover_letter_pdf": (
            artifact.cover_letter_pdf_path,
            "application/pdf",
            f"careerpilot_job{artifact.job_id}_cover_letter_v{artifact.version}.pdf",
        ),
    }
    if kind not in mapping:
        raise HTTPException(status_code=400, detail=f"Invalid artifact kind: {kind}")

    raw_path, media_type, filename = mapping[kind]
    if not raw_path:
        raise HTTPException(status_code=404, detail="Requested file not generated")

    path = Path(raw_path).resolve()
    storage_root = get_settings().storage_path.resolve()
    if storage_root not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="Stored artifact file not found")

    return FileResponse(path=str(path), media_type=media_type, filename=filename)
