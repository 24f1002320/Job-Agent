# CareerPilot AI

A production-oriented, **human-in-the-loop** AI job application assistant built with FastAPI, SQLite/SQLAlchemy, Tailwind CSS, PyMuPDF, `python-docx`, and APScheduler.

**Core Safety Guarantee:** No application may ever be submitted without explicit, authenticated, CSRF-protected user approval bound to an exact SHA-256 snapshot of the job listing and tailored resume version.

---

## Completed Roadmap

- [x] **Phase 1:** Project foundation, SQLite/SQLAlchemy schema (9 tables), deterministic 10-state machine, and responsive dashboard
- [x] **Phase 2:** Local PDF/DOCX resume upload, text extraction, structured profile generation, and editable profile page
- [x] **Phase 3:** Permitted job discovery (mock + authorized feed), deduplication, expiry filtering, separate mandatory eligibility checks, 0–100 matching score, and APScheduler
- [x] **Phase 4:** ATS-friendly tailored resume (DOCX + PDF) and cover letter generation, zero-fabrication check, and version tracking
- [x] **Phase 5:** Gmail API OAuth 2.0 provider, local console outbox, expiring single-use hashed approval tokens, read-only `GET /approvals/review`, and authenticated CSRF-protected `POST /approvals/confirm`
- [x] **Phase 6:** Guarded application submission agent (`mock`, `official_api` stub, `playwright` stub), duplicate prevention, `MANUAL_ACTION_REQUIRED` handling, and confirmation evidence requirement
- [x] **Phase 7:** Full E2E & security hardening tests, HTTP security headers, HTML email escaping, URL scheme validation, and deployment guide

---

## Quick Start (Local Development — Zero Paid API Keys Needed)

```bash
# 1. Create and activate a virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 2. Install dependencies
pip install -r requirements.txt

# 3. Create your local .env from template
cp .env.example .env

# 4. Run the application
python3 main.py
# or: uvicorn app.main:app --reload
```

Open:
- Dashboard: `http://127.0.0.1:8000`
- Profile & Master Resume: `http://127.0.0.1:8000/profile`
- Approvals: `http://127.0.0.1:8000/approvals`
- Interactive OpenAPI Docs: `http://127.0.0.1:8000/docs`

Default local approval login (change immediately in `.env`):
- Username: `admin` (`APPROVAL_AUTH_USERNAME`)
- Password: `careerpilot-dev` (`APPROVAL_AUTH_PASSWORD`)

---

## Running Automated Tests

```bash
pytest -v
```

All tests use isolated temporary SQLite databases, synthetic PDF/DOCX resumes, mock job feeds, local email outbox, and mock submission providers — zero external network calls or real applications.

---

## Environment Configuration

See [`.env.example`](.env.example) for all options:

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `APP_ENV` | `development` | Set `production` to enable `Secure` session cookies behind HTTPS |
| `SECRET_KEY` | dev placeholder | Strong random secret used for HMAC-signed session cookies |
| `DATABASE_URL` | `sqlite:///./careerpilot.db` | SQLAlchemy database URL |
| `STORAGE_DIR` | `./storage` | Local directory for master resumes, tailored docs, and evidence |
| `DEFAULT_MIN_MATCH_SCORE` | `70` | Default threshold (0–100) for shortlisting eligible jobs |
| `APPROVAL_TOKEN_TTL_HOURS` | `48` | Expiry window for single-use approval tokens |
| `APP_BASE_URL` | `http://127.0.0.1:8000` | Base URL used inside approval email review links |
| `APPROVAL_RECIPIENT_EMAIL` | `you@example.com` | Destination email for approval requests |
| `APPROVAL_AUTH_USERNAME` / `PASSWORD` | `admin` / dev default | Credentials required to confirm Approve/Reject POSTs |
| `JOB_SOURCE_PROVIDER` | `mock` | `mock` or `authorized_feed` |
| `SCHEDULER_ENABLED` | `false` | Set `true` to enable daily APScheduler discovery |
| `EMAIL_PROVIDER` | `console` | `console` (local outbox) or `gmail` (OAuth 2.0) |
| `SUBMITTER_MODE` | `mock` | `mock`, `official_api`, or `playwright` |

---

## Optional Gmail OAuth Setup

1. Create an OAuth 2.0 Desktop Client in Google Cloud Console with the **Gmail API** enabled.
2. Download the client secrets JSON to a gitignored path (e.g., `./credentials.json`).
3. Install optional Google packages:
   ```bash
   pip install google-api-python-client google-auth-oauthlib
   ```
4. Set in `.env`:
   ```env
   EMAIL_PROVIDER=gmail
   GMAIL_CREDENTIALS_FILE=./credentials.json
   GMAIL_TOKEN_FILE=./token.json
   APPROVAL_RECIPIENT_EMAIL=you@example.com
   ```
5. Never commit `credentials.json`, `token.json`, or `.env`.

---

## Production Deployment Notes

1. **Secrets:** Generate a strong `SECRET_KEY` (`python3 -c "import secrets; print(secrets.token_urlsafe(48))"`), set a strong `APPROVAL_AUTH_PASSWORD`, and set `APP_ENV=production` and `DEBUG=false`.
2. **HTTPS:** Always run behind an HTTPS reverse proxy (e.g., Nginx or Caddy) so session cookies (`Secure`, `HttpOnly`, `SameSite=Lax`) and approval links are encrypted in transit.
3. **Server command:**
   ```bash
   uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
   ```
   *(Keep `--workers 1` when using SQLite + in-process `APScheduler`, or move to PostgreSQL + dedicated worker for multi-worker deployments.)*
4. **Backups:** Back up your SQLite database file and `storage/master_resumes/` periodically.

---

## Security Summary

- **Deterministic state machine:** `APPROVED`, `SUBMITTING`, and `APPLIED` cannot be set via the generic transition API (`403`).
- **Approval links are read-only:** `GET /approvals/review?token=...` never mutates state or submits anything; `Referrer-Policy: no-referrer` prevents token leakage.
- **Hashed single-use expiring tokens:** Only `SHA-256(token)` is stored in SQLite; tokens are bound to `snapshot_hash` covering job fields + exact tailored artifact hash.
- **CSRF + Auth:** `POST /approvals/confirm` requires both a valid HMAC-signed session cookie and a matching CSRF token.
- **XSS & URL safety:** Jinja2 auto-escaping, safe DOM `textContent`, `html.escape` in approval emails, and `http://`/`https://`-only URL validation during job discovery.
- **No fabrication:** Tailoring only reorganizes verified profile items and logs unverified missing job keywords explicitly.
- **Confirmation evidence required:** Submissions are never marked `APPLIED` without `confirmation_id` or `confirmation_evidence`.
