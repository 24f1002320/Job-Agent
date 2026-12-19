"""Routes for login, approval request emails, read-only review, and authenticated POST confirmation."""

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models.approval import ApprovalRequest
from app.models.job import Job
from app.services.approval_service import (
    ApprovalError,
    create_approval_request,
    decide_approval,
    validate_approval_token,
)
from app.services.auth import (
    SESSION_COOKIE_NAME,
    create_session_cookie_value,
    get_session,
    verify_credentials,
    verify_csrf,
)

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

router = APIRouter(tags=["approvals"])


class ApprovalRequestOut(BaseModel):
    """Public metadata only — never exposes token_hash or plaintext tokens."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: int
    artifact_id: int | None = None
    snapshot_hash: str
    status: str
    expires_at: str
    used_at: str | None = None
    sent_at: str | None = None
    email_message_id: str | None = None


def _to_out(r: ApprovalRequest) -> ApprovalRequestOut:
    return ApprovalRequestOut(
        id=r.id,
        job_id=r.job_id,
        artifact_id=r.artifact_id,
        snapshot_hash=r.snapshot_hash[:12],
        status=r.status,
        expires_at=r.expires_at.isoformat(),
        used_at=r.used_at.isoformat() if r.used_at else None,
        sent_at=r.sent_at.isoformat() if r.sent_at else None,
        email_message_id=r.email_message_id,
    )


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = Query(default="/approvals")) -> HTMLResponse:
    settings = get_settings()
    return templates.TemplateResponse(
        request=request,
        name="login.html",
        context={"app_name": settings.app_name, "next_url": next, "error": ""},
    )


@router.post("/login")
def login_submit(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    next_url: str = Form(default="/approvals"),
):
    if not verify_credentials(username, password):
        settings = get_settings()
        return templates.TemplateResponse(
            request=request,
            name="login.html",
            context={
                "app_name": settings.app_name,
                "next_url": next_url,
                "error": "Invalid username or password.",
            },
            status_code=401,
        )

    settings = get_settings()
    cookie_val, _csrf = create_session_cookie_value(username)
    # Prevent open redirects: allow only relative local paths.
    safe_next = next_url if next_url.startswith("/") and not next_url.startswith("//") else "/approvals"
    resp = RedirectResponse(url=safe_next, status_code=303)
    resp.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_val,
        httponly=True,
        samesite="lax",
        secure=settings.app_env.lower() == "production",
    )
    return resp


@router.post("/logout")
def logout_submit():
    resp = RedirectResponse(url="/", status_code=303)
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@router.get("/approvals", response_class=HTMLResponse)
def approvals_page(request: Request, db: Session = Depends(get_db)) -> HTMLResponse:
    settings = get_settings()
    requests = (
        db.query(ApprovalRequest)
        .order_by(ApprovalRequest.created_at.desc())
        .all()
    )
    jobs_map = {j.id: j for j in db.query(Job).all()}
    return templates.TemplateResponse(
        request=request,
        name="approvals.html",
        context={
            "app_name": settings.app_name,
            "requests": requests,
            "jobs_map": jobs_map,
            "session": get_session(request),
            "email_provider": settings.email_provider,
        },
    )


@router.get("/api/approvals", response_model=list[ApprovalRequestOut])
def list_approvals(db: Session = Depends(get_db)) -> list[ApprovalRequestOut]:
    rows = db.query(ApprovalRequest).order_by(ApprovalRequest.created_at.desc()).all()
    return [_to_out(r) for r in rows]


@router.post("/api/jobs/{job_id}/request-approval", response_model=ApprovalRequestOut)
def request_approval_endpoint(job_id: int, db: Session = Depends(get_db)) -> ApprovalRequestOut:
    job = db.query(Job).filter(Job.id == job_id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    try:
        req, _raw_token = create_approval_request(db, job)
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    return _to_out(req)


@router.get("/approvals/review", response_class=HTMLResponse)
def review_approval_page(
    request: Request,
    token: str = Query(default=""),
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Strictly READ-ONLY preview page. Opening this URL never approves or submits anything."""
    settings = get_settings()
    session = get_session(request)

    try:
        req, job, artifact = validate_approval_token(db, token)
    except ApprovalError as exc:
        return templates.TemplateResponse(
            request=request,
            name="approval_review.html",
            context={
                "app_name": settings.app_name,
                "error": str(exc),
                "req": None,
                "job": None,
                "artifact": None,
                "token": "",
                "session": session,
                "login_redirect": f"/login?next={quote('/approvals/review?token=' + token)}",
                "match": None,
            },
            status_code=exc.status_code,
        )

    latest_match = max(job.matches, key=lambda m: m.evaluated_at) if job.matches else None
    return templates.TemplateResponse(
        request=request,
        name="approval_review.html",
        context={
            "app_name": settings.app_name,
            "error": "",
            "req": req,
            "job": job,
            "artifact": artifact,
            "match": latest_match,
            "token": token,
            "session": session,
            "login_redirect": f"/login?next={quote('/approvals/review?token=' + token)}",
        },
    )


@router.post("/approvals/confirm")
def confirm_approval_post(
    request: Request,
    token: str = Form(...),
    action: str = Form(...),
    csrf_token: str = Form(...),
    db: Session = Depends(get_db),
):
    """Authenticated, CSRF-protected POST endpoint executing Approve or Reject.

    Phase 5 does NOT submit any real application — APPROVED is recorded cleanly.
    """
    session = get_session(request)
    if not session:
        raise HTTPException(
            status_code=401,
            detail="Authentication required to confirm an approval decision.",
        )

    if not verify_csrf(session, csrf_token):
        raise HTTPException(
            status_code=403,
            detail="Invalid or missing CSRF token.",
        )

    client_ip = request.client.host if request.client else ""
    try:
        req, job = decide_approval(
            db,
            token,
            action,
            actor=f"user:{session.get('u', 'unknown')}",
            decision_ip=client_ip,
        )
    except ApprovalError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    return {
        "approval_request_id": req.id,
        "job_id": job.id,
        "status": req.status,
        "job_state": job.state,
        "submission_triggered": False,
        "message": (
            f"Recorded decision: {req.status}. No application was submitted in Phase 5."
        ),
    }
