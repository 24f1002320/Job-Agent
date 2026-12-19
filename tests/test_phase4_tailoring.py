"""Tests for Phase 4: ATS-friendly tailored resume & cover letter generation."""

import pymupdf
import pytest
from docx import Document

from app.config import get_settings
from app.models.job import Job, JobState


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_tailor_generates_docx_pdf_cover_letter_with_zero_fabrication(client):
    # Set a verified candidate profile missing "Kubernetes" and "Airflow"
    profile_payload = {
        "full_name": "Priya Verma",
        "phone": "+91 90000 11111",
        "location": "Remote, India",
        "summary": "Python developer focused on FastAPI backends and SQL testing.",
        "education_json": [{"title": "B.Tech CS", "dates": "2020 - 2024", "details": []}],
        "experience_json": [
            {
                "title": "Backend Intern | Demo Systems",
                "dates": "2024",
                "details": ["Built REST APIs using FastAPI and SQLAlchemy."],
            }
        ],
        "projects_json": [
            {
                "title": "Job Tracker API",
                "dates": "2025",
                "details": ["Automated API checks with Pytest and Python."],
            }
        ],
        "skills_json": ["Python", "FastAPI", "SQL", "Pytest", "Git"],
        "target_roles_json": ["Python Backend Engineer"],
        "preferred_locations_json": ["Remote"],
        "experience_level": "entry",
        "employment_type": "full_time",
        "min_match_score": 70,
    }
    assert client.put("/api/profile", json=profile_payload).status_code == 200

    # Pick the SHORTLISTED seeded job (Aurora FinTech — requires Docker & Production LLM evals)
    shortlisted = client.get("/api/jobs?state=SHORTLISTED").json()[0]
    job_id = shortlisted["id"]

    res = client.post(f"/api/jobs/{job_id}/tailor")
    assert res.status_code == 200, res.text
    v1 = res.json()
    assert v1["version"] == 1
    assert v1["tailoring_diff_json"]["fabrication_check"] == "PASSED_ZERO_INVENTED_ITEMS"
    assert "Python" in v1["tailoring_diff_json"]["prioritized_skills"]
    # Docker is NOT in candidate profile -> must NOT be fabricated into cover letter or resume
    assert "Docker" not in v1["cover_letter_text"]
    assert "Docker" in v1["tailoring_diff_json"]["unverified_missing_keywords"]

    # Job transitions SHORTLISTED -> RESUME_GENERATED
    job_after = client.get(f"/api/jobs/{job_id}").json()
    assert job_after["state"] == JobState.RESUME_GENERATED.value

    # Download DOCX and verify it parses and omits Docker
    docx_res = client.get(v1["resume_docx_url"])
    assert docx_res.status_code == 200
    assert docx_res.content.startswith(b"PK")
    from io import BytesIO
    docx_text = "\n".join(p.text for p in Document(BytesIO(docx_res.content)).paragraphs)
    assert "Priya Verma" in docx_text
    assert "FastAPI" in docx_text
    assert "Docker" not in docx_text

    # Download PDF resume & cover letter and verify valid PDF headers + content
    pdf_res = client.get(v1["resume_pdf_url"])
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF")
    with pymupdf.open(stream=pdf_res.content, filetype="pdf") as pdf:
        pdf_text = "\n".join(page.get_text("text") for page in pdf)
    assert "Priya Verma" in pdf_text
    assert "Docker" not in pdf_text

    cover_res = client.get(v1["cover_letter_pdf_url"])
    assert cover_res.status_code == 200
    assert cover_res.content.startswith(b"%PDF")

    # Regenerating creates version 2 cleanly without overwriting version 1
    v2 = client.post(f"/api/jobs/{job_id}/tailor").json()
    assert v2["version"] == 2
    history = client.get(f"/api/jobs/{job_id}/artifacts").json()
    assert [h["version"] for h in history] == [2, 1]
    assert client.get(v1["resume_pdf_url"]).status_code == 200
    assert client.get(v2["resume_pdf_url"]).status_code == 200
