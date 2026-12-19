"""Email service supporting local console/mock outbox and Gmail API OAuth 2.0.

Security:
- Never logs raw approval tokens or OAuth credentials.
- Approval links are strictly read-only GET URLs pointing to /approvals/review.
"""

from __future__ import annotations

import base64
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from uuid import uuid4

from app.config import get_settings

logger = logging.getLogger(__name__)


@dataclass
class ApprovalEmailPayload:
    to_email: str
    subject: str
    company: str
    job_title: str
    suitability_score: int | None
    application_url: str
    review_url: str
    artifact_version: int | None
    artifact_hash_short: str
    cover_letter_preview: str
    expires_at_iso: str
    attachments: list[Path] = field(default_factory=list)


# Local mock outbox for development & automated tests.
SENT_OUTBOX: list[dict] = []


class EmailProvider(ABC):
    @property
    @abstractmethod
    def name(self) -> str: ...

    @abstractmethod
    def send_approval_email(self, payload: ApprovalEmailPayload) -> str: ...


def _build_plain_and_html(payload: ApprovalEmailPayload) -> tuple[str, str]:
    import html as html_lib

    score_str = f"{payload.suitability_score}/100" if payload.suitability_score is not None else "Not scored"
    version_str = f"v{payload.artifact_version}" if payload.artifact_version is not None else "N/A"
    safe_company = html_lib.escape(payload.company)
    safe_title = html_lib.escape(payload.job_title)
    safe_app_url = html_lib.escape(payload.application_url, quote=True)
    safe_review_url = html_lib.escape(payload.review_url, quote=True)
    safe_hash = html_lib.escape(payload.artifact_hash_short)
    safe_expires = html_lib.escape(payload.expires_at_iso)

    plain = (
        f"CareerPilot AI — Approval Required\n\n"
        f"Company: {payload.company}\n"
        f"Position: {payload.job_title}\n"
        f"Suitability Score: {score_str}\n"
        f"Resume Version: {version_str} (#{payload.artifact_hash_short})\n"
        f"Job Posting URL: {payload.application_url}\n"
        f"Expires At (UTC): {payload.expires_at_iso}\n\n"
        f"Review & Approve/Reject (opens read-only confirmation page):\n"
        f"{payload.review_url}\n\n"
        f"Note: Opening this link will NOT submit any application.\n"
        f"Cover Letter Preview:\n{payload.cover_letter_preview[:600]}\n"
    )
    html = f"""
    <div style="font-family:sans-serif;max-width:600px;margin:0 auto;color:#0f172a;">
      <h2>CareerPilot AI &mdash; Approval Required</h2>
      <p><strong>Company:</strong> {safe_company}</p>
      <p><strong>Position:</strong> {safe_title}</p>
      <p><strong>Suitability Score:</strong> {score_str}</p>
      <p><strong>Tailored Resume Version:</strong> {version_str} (<code>#{safe_hash}</code>)</p>
      <p><strong>Posting URL:</strong> <a href="{safe_app_url}">{safe_app_url}</a></p>
      <p><strong>Expires At (UTC):</strong> {safe_expires}</p>
      <p style="margin:24px 0;">
        <a href="{safe_review_url}"
           style="background:#4f46e5;color:#fff;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600;">
          Review &amp; Decide
        </a>
      </p>
      <p style="font-size:12px;color:#64748b;">
        Opening this link shows a read-only preview page and will <strong>never</strong> submit an application.
        You must sign in and explicitly confirm via POST.
      </p>
    </div>
    """
    return plain, html


class ConsoleEmailProvider(EmailProvider):
    """Local mock provider storing approval emails in SENT_OUTBOX (zero network calls)."""

    @property
    def name(self) -> str:
        return "console"

    def send_approval_email(self, payload: ApprovalEmailPayload) -> str:
        msg_id = f"mock-{uuid4().hex[:12]}"
        plain, html = _build_plain_and_html(payload)
        SENT_OUTBOX.append(
            {
                "message_id": msg_id,
                "to_email": payload.to_email,
                "subject": payload.subject,
                "company": payload.company,
                "job_title": payload.job_title,
                "review_url": payload.review_url,
                "plain": plain,
                "html": html,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        # Never log the raw token inside review_url.
        logger.info(
            "Mock approval email queued: id=%s company=%s role=%s",
            msg_id,
            payload.company,
            payload.job_title,
        )
        return msg_id


class GmailOAuthProvider(EmailProvider):
    """Sends approval emails via Gmail API using OAuth 2.0 user credentials.

    Requires optional packages: google-api-python-client, google-auth-oauthlib.
    Configure GMAIL_CREDENTIALS_FILE and GMAIL_TOKEN_FILE in .env.
    """

    SCOPES = ["https://www.googleapis.com/auth/gmail.send"]

    @property
    def name(self) -> str:
        return "gmail"

    def _get_gmail_service(self):
        settings = get_settings()
        if not settings.gmail_credentials_file or not settings.gmail_token_file:
            raise RuntimeError(
                "Gmail OAuth is not configured. Set GMAIL_CREDENTIALS_FILE and GMAIL_TOKEN_FILE in .env."
            )
        try:
            from google.auth.transport.requests import Request as GoogleRequest
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise RuntimeError(
                "Gmail OAuth dependencies are not installed. "
                "Install google-api-python-client and google-auth-oauthlib."
            ) from exc

        token_path = Path(settings.gmail_token_file)
        creds = None
        if token_path.exists():
            creds = Credentials.from_authorized_user_file(str(token_path), self.SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(GoogleRequest())
            else:
                flow = InstalledAppFlow.from_client_secrets_file(
                    settings.gmail_credentials_file, self.SCOPES
                )
                creds = flow.run_local_server(port=0)
            token_path.write_text(creds.to_json(), encoding="utf-8")

        return build("gmail", "v1", credentials=creds)

    def send_approval_email(self, payload: ApprovalEmailPayload) -> str:
        service = self._get_gmail_service()
        plain, html = _build_plain_and_html(payload)

        msg = EmailMessage()
        msg["To"] = payload.to_email
        msg["Subject"] = payload.subject
        msg.set_content(plain)
        msg.add_alternative(html, subtype="html")

        for att_path in payload.attachments:
            if att_path and att_path.exists():
                subtype = "pdf" if att_path.suffix.lower() == ".pdf" else "octet-stream"
                maintype = "application"
                msg.add_attachment(
                    att_path.read_bytes(),
                    maintype=maintype,
                    subtype=subtype,
                    filename=att_path.name,
                )

        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
        response = service.users().messages().send(userId="me", body={"raw": raw}).execute()
        return str(response.get("id", ""))


def build_email_provider() -> EmailProvider:
    settings = get_settings()
    if settings.email_provider == "gmail":
        return GmailOAuthProvider()
    return ConsoleEmailProvider()
