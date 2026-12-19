"""Local-only PDF/DOCX resume text extraction and structured profile parsing.

Security & privacy:
- Never sends resume text or personal data to any external API.
- Validates file extension, content signature, and maximum upload size.
- Uses SHA-256 content hashing and UUID-based filenames when storing originals.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

MAX_RESUME_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_EXTENSIONS = {".pdf", ".docx"}

# Known skill vocabulary for deterministic offline extraction.
KNOWN_SKILLS = [
    "Python",
    "FastAPI",
    "Django",
    "Flask",
    "JavaScript",
    "TypeScript",
    "React",
    "Node.js",
    "HTML",
    "CSS",
    "Tailwind CSS",
    "SQL",
    "SQLite",
    "PostgreSQL",
    "MySQL",
    "MongoDB",
    "SQLAlchemy",
    "Redis",
    "Docker",
    "Kubernetes",
    "AWS",
    "GCP",
    "Azure",
    "Git",
    "GitHub Actions",
    "Linux",
    "Pytest",
    "Playwright",
    "Selenium",
    "REST APIs",
    "GraphQL",
    "Pandas",
    "NumPy",
    "Scikit-learn",
    "PyTorch",
    "TensorFlow",
    "Airflow",
    "Machine Learning",
    "NLP",
    "LLM",
    "Java",
    "C++",
    "Go",
]

SECTION_HEADERS = {
    "summary": {"summary", "profile", "objective", "about", "about me", "professional summary"},
    "skills": {"skills", "technical skills", "core skills", "technologies", "tech stack"},
    "experience": {
        "experience",
        "work experience",
        "professional experience",
        "employment",
        "internships",
    },
    "projects": {"projects", "personal projects", "academic projects", "key projects"},
    "education": {"education", "academic background", "qualifications"},
}

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{3,5}\)?[\s.-]?)?\d{3,5}[\s.-]?\d{4}")
BULLET_RE = re.compile(r"^[•\-\*\u2022\u25cf\u25e6]\s*")
DATE_RANGE_RE = re.compile(
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4})"
    r"\s*(?:-|–|—|to)\s*"
    r"((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|\d{4}|Present|Current)",
    re.IGNORECASE,
)


class ResumeValidationError(ValueError):
    """Raised when an uploaded resume file fails validation or parsing."""


def sanitize_filename(filename: str) -> str:
    """Strip directory components and keep a clean display filename."""
    base = Path(filename or "resume").name
    cleaned = re.sub(r"[^A-Za-z0-9._ -]+", "_", base).strip()
    return cleaned or "resume"


def validate_resume_upload(filename: str, content: bytes) -> str:
    """Validate extension, size, and basic magic bytes. Return normalized extension."""
    ext = Path(filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ResumeValidationError(
            f"Unsupported file format '{ext or 'unknown'}'. Upload a PDF or DOCX file."
        )
    if not content:
        raise ResumeValidationError("Uploaded file is empty.")
    if len(content) > MAX_RESUME_BYTES:
        raise ResumeValidationError("File exceeds maximum allowed size of 10 MB.")

    # Basic magic-byte check to reject renamed non-PDF/DOCX files.
    if ext == ".pdf" and not content.startswith(b"%PDF"):
        raise ResumeValidationError("File content does not match a valid PDF header.")
    if ext == ".docx" and not content.startswith(b"PK"):
        raise ResumeValidationError("File content does not match a valid DOCX archive.")
    return ext


def compute_sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def extract_text_from_pdf(file_path: Path) -> str:
    """Extract text locally from a PDF file using PyMuPDF."""
    import pymupdf

    pages: list[str] = []
    with pymupdf.open(str(file_path)) as doc:
        for page in doc:
            pages.append(page.get_text("text"))
    return "\n".join(pages).strip()


def extract_text_from_docx(file_path: Path) -> str:
    """Extract text locally from a DOCX file using python-docx."""
    from docx import Document

    doc = Document(str(file_path))
    lines: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            lines.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                lines.append(" | ".join(cells))
    return "\n".join(lines).strip()


def extract_resume_text(file_path: Path, ext: str) -> str:
    """Dispatch text extraction based on validated extension."""
    if ext == ".pdf":
        return extract_text_from_pdf(file_path)
    if ext == ".docx":
        return extract_text_from_docx(file_path)
    raise ResumeValidationError(f"Unsupported extension: {ext}")


def _detect_section(line: str) -> str | None:
    cleaned = re.sub(r"[:\-–—_]+$", "", line.strip()).strip().lower()
    if len(cleaned) > 40:
        return None
    for section_key, aliases in SECTION_HEADERS.items():
        if cleaned in aliases:
            return section_key
    return None


def _split_sections(text: str) -> tuple[list[str], dict[str, list[str]]]:
    header_lines: list[str] = []
    sections: dict[str, list[str]] = {k: [] for k in SECTION_HEADERS}
    current: str | None = None

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        detected = _detect_section(line)
        if detected is not None:
            current = detected
            continue
        if current is None:
            header_lines.append(line)
        else:
            sections[current].append(line)

    return header_lines, sections


def _extract_skills(full_text: str, skill_lines: list[str]) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def _add(skill: str) -> None:
        cleaned = BULLET_RE.sub("", skill).strip(" .;,:")
        if not cleaned or len(cleaned) > 40:
            return
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            found.append(cleaned)

    # First parse explicit skills section tokens.
    for line in skill_lines:
        # Remove category prefix like "Languages: Python, SQL"
        content = line.split(":", 1)[1] if ":" in line else line
        for token in re.split(r"[,|;/•]", content):
            if token.strip():
                _add(token)

    # Also match known vocabulary anywhere in the resume text.
    lowered = full_text.lower()
    for skill in KNOWN_SKILLS:
        pattern = r"(?<![A-Za-z0-9])" + re.escape(skill.lower()) + r"(?![A-Za-z0-9])"
        if re.search(pattern, lowered) and skill.lower() not in seen:
            _add(skill)

    return found


def _parse_entries(lines: list[str], default_label: str) -> list[dict[str, Any]]:
    """Group section lines into structured dict entries with title, dates, and details."""
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None

    for line in lines:
        is_bullet = bool(BULLET_RE.match(line))
        clean = BULLET_RE.sub("", line).strip()
        if not clean:
            continue

        if not is_bullet:
            date_match = DATE_RANGE_RE.search(clean)
            if current is None or date_match or len(current["details"]) > 0:
                if current is not None:
                    entries.append(current)
                title = clean
                dates = ""
                if date_match:
                    dates = date_match.group(0).strip()
                    title = clean.replace(date_match.group(0), "").strip(" |,-–—")
                current = {
                    "title": title or default_label,
                    "dates": dates,
                    "details": [],
                }
            else:
                current["details"].append(clean)
        else:
            if current is None:
                current = {"title": default_label, "dates": "", "details": []}
            current["details"].append(clean)

    if current is not None:
        entries.append(current)
    return entries


def parse_resume_to_profile(raw_text: str) -> dict[str, Any]:
    """Deterministically extract a structured candidate profile from raw resume text."""
    header_lines, sections = _split_sections(raw_text)

    # Candidate name heuristic: first header line without email/phone/URL.
    full_name = ""
    location = ""
    phone = ""
    for line in header_lines:
        if not phone:
            pm = PHONE_RE.search(line)
            if pm:
                phone = pm.group(0).strip()
        if not full_name and not EMAIL_RE.search(line) and "http" not in line.lower():
            if len(line.split()) <= 5:
                full_name = line
                continue
        if not location and not EMAIL_RE.search(line) and not PHONE_RE.search(line):
            if "," in line and len(line) <= 60:
                location = line

    summary = " ".join(sections["summary"]).strip()
    skills = _extract_skills(raw_text, sections["skills"])
    education = _parse_entries(sections["education"], default_label="Education")
    experience = _parse_entries(sections["experience"], default_label="Experience")
    projects = _parse_entries(sections["projects"], default_label="Project")

    return {
        "full_name": full_name,
        "phone": phone,
        "location": location,
        "summary": summary,
        "skills_json": skills,
        "education_json": education,
        "experience_json": experience,
        "projects_json": projects,
    }
