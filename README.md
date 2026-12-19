# CareerPilot AI

Production-oriented, human-in-the-loop AI job application assistant.
Every application requires explicit, deterministically verified user approval before submission.

## Current Status

- [x] **Phase 1:** Project foundation, SQLite/SQLAlchemy database, deterministic 10-state machine, and dashboard
- [x] **Phase 2:** Resume upload (PDF/DOCX), local text extraction, structured profile generation, and editable profile page
- [x] **Phase 3:** Job discovery (mock + authorized feed), deduplication, expiry filtering, eligibility checks, scoring, and APScheduler
- [x] **Phase 4:** ATS-friendly tailored resume (DOCX/PDF) and cover letter generation, zero-fabrication checks, and version tracking
- [x] **Phase 5:** Gmail OAuth provider, console mock outbox, single-use expiring hashed approval tokens, and authenticated CSRF-protected approval flow
- [x] **Phase 6:** Guarded application agent (mock, official API stub, Playwright stub), duplicate prevention, manual action handling, and evidence capture
- [ ] Phase 7: End-to-end testing, security hardening & deployment

## Quick Start (Local Development)

No paid API credentials are required for local development (mock providers are enabled by default).

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install Phase 1 dependencies
pip install -r requirements.txt

# 3. Copy environment template (optional; defaults already work locally)
cp .env.example .env

# 4. Run the application
python3 main.py
# or: uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` in your browser to view the dashboard, or `http://127.0.0.1:8000/docs` for interactive OpenAPI documentation.

## Running Tests

```bash
pytest -v
```
