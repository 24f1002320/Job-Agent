"""Tests for Phase 2: local PDF/DOCX resume upload, extraction, and editable profile.

All test resumes use synthetic data and are processed strictly locally with zero external calls.
"""

from io import BytesIO

import pymupdf
import pytest
from docx import Document

from app.config import get_settings


SAMPLE_RESUME_LINES = [
    "Aarav Sharma",
    "Bengaluru, India",
    "aarav.sharma@example.com | +91 98765 43210",
    "Summary",
    "Backend Python developer focused on reliable FastAPI services and automated testing.",
    "Skills",
    "Languages & Tools: Python, FastAPI, SQL, SQLAlchemy, Git, Pytest, Docker",
    "Experience",
    "Junior Software Engineer | Example Labs | Jan 2024 - Present",
    "- Built REST APIs with FastAPI and SQLAlchemy.",
    "- Wrote automated Pytest suites reaching 90% coverage.",
    "Projects",
    "CareerPilot Prototype | 2025",
    "- Designed a local-first job tracker using Python and SQLite.",
    "Education",
    "B.S. in Data Science | Example Institute | 2021 - 2025",
]


def _make_sample_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    text = "\n".join(SAMPLE_RESUME_LINES)
    page.insert_text((50, 50), text, fontsize=11)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _make_sample_docx_bytes() -> bytes:
    doc = Document()
    for line in SAMPLE_RESUME_LINES:
        doc.add_paragraph(line)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def _isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_DIR", str(tmp_path / "storage"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_profile_page_and_get_api(client):
    html_res = client.get("/profile")
    assert html_res.status_code == 200
    assert "Candidate Profile" in html_res.text

    api_res = client.get("/api/profile")
    assert api_res.status_code == 200
    data = api_res.json()
    assert "skills_json" in data
    assert "min_match_score" in data


def test_upload_pdf_resume_extracts_structured_profile(client):
    pdf_bytes = _make_sample_pdf_bytes()
    res = client.post(
        "/api/profile/resume",
        files={"file": ("sample_resume.pdf", pdf_bytes, "application/pdf")},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert "No data was sent to external services" in body["message"]

    profile = body["profile"]
    assert profile["full_name"] == "Aarav Sharma"
    assert "Python" in profile["skills_json"]
    assert "FastAPI" in profile["skills_json"]
    assert len(profile["experience_json"]) >= 1
    assert len(profile["projects_json"]) >= 1
    assert len(profile["education_json"]) >= 1

    # Preserved original file can be downloaded cleanly
    resume_id = body["resume"]["id"]
    dl = client.get(f"/api/profile/resumes/{resume_id}/download")
    assert dl.status_code == 200
    assert dl.content == pdf_bytes


def test_upload_docx_resume_and_version_history(client):
    # First upload a PDF
    pdf_bytes = _make_sample_pdf_bytes()
    first = client.post(
        "/api/profile/resume",
        files={"file": ("v1.pdf", pdf_bytes, "application/pdf")},
    )
    assert first.status_code == 200

    # Then upload a DOCX — previous PDF should remain archived
    docx_bytes = _make_sample_docx_bytes()
    second = client.post(
        "/api/profile/resume",
        files={
            "file": (
                "v2.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert second.status_code == 200, second.text
    body = second.json()
    assert body["resume"]["file_type"] == "docx"
    assert body["resume"]["is_active"] is True
    assert "Pytest" in body["profile"]["skills_json"]

    history = client.get("/api/profile/resumes").json()
    assert len(history) == 2
    active_count = sum(1 for r in history if r["is_active"])
    assert active_count == 1


def test_upload_rejects_invalid_extension_and_spoofed_header(client):
    bad_ext = client.post(
        "/api/profile/resume",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
    )
    assert bad_ext.status_code == 400

    spoofed_pdf = client.post(
        "/api/profile/resume",
        files={"file": ("fake.pdf", b"not actually a pdf", "application/pdf")},
    )
    assert spoofed_pdf.status_code == 400

    empty_pdf = client.post(
        "/api/profile/resume",
        files={"file": ("empty.pdf", b"", "application/pdf")},
    )
    assert empty_pdf.status_code == 400


def test_edit_profile_and_job_preferences(client):
    payload = {
        "full_name": "Aarav Sharma (Edited)",
        "phone": "+91 98765 43210",
        "location": "Remote (India)",
        "summary": "Edited summary for backend and AI roles.",
        "education_json": [{"title": "B.S. Data Science", "dates": "2021 - 2025", "details": []}],
        "experience_json": [],
        "projects_json": [],
        "skills_json": ["Python", "FastAPI", "SQL", "Playwright"],
        "target_roles_json": ["Backend Engineer", "AI Application Engineer"],
        "preferred_locations_json": ["Remote", "Bengaluru"],
        "expected_salary_min": 800000,
        "expected_salary_max": 1400000,
        "experience_level": "entry",
        "employment_type": "full_time",
        "min_match_score": 75,
    }
    res = client.put("/api/profile", json=payload)
    assert res.status_code == 200, res.text
    saved = res.json()
    assert saved["full_name"] == "Aarav Sharma (Edited)"
    assert saved["min_match_score"] == 75
    assert "Playwright" in saved["skills_json"]

    # Invalid salary range rejected
    bad = dict(payload, expected_salary_min=2000000, expected_salary_max=1000000)
    assert client.put("/api/profile", json=bad).status_code == 400
