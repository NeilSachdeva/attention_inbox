from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import EmailAccount, EmailItem, SenderProfile
from app.routes.auth import require_user
from app.services.scoring import score_needs_further_items_with_openai
from app.services.sync import sync_account

router = APIRouter(prefix="/actions", tags=["actions"])
logger = logging.getLogger(__name__)


def _htmx_response_or_redirect(request: Request, redirect_url: str = "/"):
    if request.headers.get("HX-Request"):
        return HTMLResponse("", status_code=200)
    return RedirectResponse(url=redirect_url, status_code=303)


@router.post("/emails/{email_id}/handled")
def mark_handled(email_id: str, request: Request, db: Session = Depends(get_db), user=Depends(require_user)):
    email = db.get(EmailItem, email_id)
    if not email or email.user_id != user.id:
        raise HTTPException(status_code=404)

    email.status = "handled"
    email.is_unread = False
    db.add(email)
    db.commit()
    return _htmx_response_or_redirect(request)


@router.post("/emails/{email_id}/snooze")
def snooze_email(
    email_id: str,
    request: Request,
    option: str = Form(default="1h"),
    custom_datetime: str = Form(default=""),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    email = db.get(EmailItem, email_id)
    if not email or email.user_id != user.id:
        raise HTTPException(status_code=404)

    now = datetime.now(UTC)
    if option == "1h":
        target = now + timedelta(hours=1)
    elif option == "3h":
        target = now + timedelta(hours=3)
    elif option == "tomorrow9":
        tomorrow = now + timedelta(days=1)
        target = tomorrow.replace(hour=9, minute=0, second=0, microsecond=0)
    elif option == "custom" and custom_datetime:
        target = datetime.fromisoformat(custom_datetime)
        if target.tzinfo is None:
            target = target.replace(tzinfo=UTC)
    else:
        target = now + timedelta(hours=1)

    email.snoozed_until = target.astimezone(UTC).replace(tzinfo=None)
    db.add(email)
    db.commit()
    return _htmx_response_or_redirect(request)


@router.post("/emails/{email_id}/pin-sender")
def pin_sender(email_id: str, request: Request, db: Session = Depends(get_db), user=Depends(require_user)):
    email = db.get(EmailItem, email_id)
    if not email or email.user_id != user.id:
        raise HTTPException(status_code=404)

    profile = db.scalar(
        select(SenderProfile).where(
            SenderProfile.user_id == user.id,
            SenderProfile.sender_email == email.sender_email.lower(),
        )
    )
    if not profile:
        profile = SenderProfile(user_id=user.id, sender_email=email.sender_email.lower(), is_pinned=True)
    else:
        profile.is_pinned = True
        profile.updated_at = datetime.utcnow()

    db.add(profile)
    db.commit()
    return _htmx_response_or_redirect(request)


@router.post("/scoring/openai-batch")
def run_openai_batch(
    request: Request,
    limit: int = Form(default=5),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    effective_limit = max(1, min(20, int(limit)))
    scored_count = score_needs_further_items_with_openai(db, user_id=user.id, limit=effective_limit)
    return _htmx_response_or_redirect(
        request,
        redirect_url=f"/?tab=needs_scoring&openai_scored={scored_count}",
    )


@router.post("/sync-now")
def sync_now(
    request: Request,
    tab: str = Form(default="important"),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    accounts = db.scalars(
        select(EmailAccount).where(
            EmailAccount.user_id == user.id,
            EmailAccount.is_active.is_(True),
            EmailAccount.provider == "gmail",
        )
    ).all()

    synced_accounts = 0
    fetched_total = 0
    new_total = 0
    scored_total = 0
    for account in accounts:
        try:
            result = sync_account(db, account)
            synced_accounts += 1
            fetched_total += result.get("fetched", 0)
            new_total += result.get("new", 0)
            scored_total += result.get("scored", 0)
        except Exception:  # noqa: BLE001
            logger.exception("sync-now failed for account_id=%s", account.id)

    return _htmx_response_or_redirect(
        request,
        redirect_url=(
            f"/?tab={tab}&sync_accounts={synced_accounts}"
            f"&sync_fetched={fetched_total}&sync_new={new_total}&sync_scored={scored_total}"
        ),
    )
