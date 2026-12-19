"""TailoredArtifact model for versioned resumes and cover letters."""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TailoredArtifact(Base):
    __tablename__ = "tailored_artifacts"
    __table_args__ = (
        UniqueConstraint("job_id", "version", name="uq_artifact_job_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    master_resume_id: Mapped[int | None] = mapped_column(
        ForeignKey("master_resumes.id", ondelete="SET NULL"), nullable=True
    )
    docx_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pdf_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    cover_letter_text: Mapped[str] = mapped_column(Text, default="")
    cover_letter_pdf_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    tailoring_diff_json: Mapped[dict] = mapped_column(JSON, default=dict)
    artifact_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    job: Mapped["Job"] = relationship(back_populates="artifacts")  # noqa: F821
