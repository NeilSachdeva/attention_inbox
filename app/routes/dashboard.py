from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import EmailAccount, EmailItem, EmailScore, SenderProfile
from app.routes.auth import require_user
from app.services.ranking import compute_final_score
from app.services.scoring import classify_score_bucket, compute_heuristic_thresholds

router = APIRouter(tags=["dashboard"])
templates = Jinja2Templates(directory="app/templates")


def _reason_codes(score: EmailScore | None) -> list[str]:
    if not score:
        return []
    try:
        return json.loads(score.reason_codes_json)
    except json.JSONDecodeError:
        return []


def _build_feed(db: Session, user_id: int, tab: str) -> list[dict]:
    now = datetime.now(UTC)
    items = db.scalars(
        select(EmailItem)
        .where(EmailItem.user_id == user_id)
        .order_by(EmailItem.received_at.desc())
        .limit(250)
    ).all()

    score_map = {
        s.email_item_id: s
        for s in db.scalars(
            select(EmailScore).join(EmailItem, EmailScore.email_item_id == EmailItem.id).where(EmailItem.user_id == user_id)
        ).all()
    }
    sender_map = {
        p.sender_email.lower(): p
        for p in db.scalars(select(SenderProfile).where(SenderProfile.user_id == user_id)).all()
    }

    rows = []
    heuristic_scores: list[int] = []
    for email in items:
        score = score_map.get(email.id)
        if score and not (score.model_version or "").lower().startswith("openai"):
            heuristic_scores.append(score.llm_score)

    low_threshold, high_threshold = compute_heuristic_thresholds(heuristic_scores)

    for email in items:
        score = score_map.get(email.id)
        sender_profile = sender_map.get((email.sender_email or "").lower())
        final_score = compute_final_score(email, score, sender_profile, now=now)
        bucket = classify_score_bucket(score, low_threshold=low_threshold, high_threshold=high_threshold)
        row = {
            "id": email.id,
            "subject": email.subject,
            "sender_email": email.sender_email,
            "sender_name": email.sender_name,
            "received_at": email.received_at,
            "snippet": email.snippet,
            "link_back": email.link_back,
            "status": email.status,
            "is_unread": email.is_unread,
            "snoozed_until": email.snoozed_until,
            "reason_codes": _reason_codes(score),
            "one_sentence_why": score.one_sentence_why if score else "Pending classification",
            "next_step": score.next_step if score else "read_later",
            "suggested_reply": score.suggested_reply if score else None,
            "importance_score": score.llm_score if score else None,
            "model_version": score.model_version if score else None,
            "final_score": final_score,
            "is_pinned_sender": bool(sender_profile and sender_profile.is_pinned),
            "bucket": bucket,
        }
        rows.append(row)

    def is_active_row(row: dict) -> bool:
        return row["status"] != "handled" and (
            not row["snoozed_until"] or row["snoozed_until"].replace(tzinfo=UTC) <= now
        )

    def row_in_bucket(row: dict, bucket: str) -> bool:
        return is_active_row(row) and row["bucket"] == bucket

    if tab == "snoozed":
        return [r for r in rows if r["snoozed_until"] and r["snoozed_until"].replace(tzinfo=UTC) > now]

    if tab == "recent":
        return sorted([r for r in rows if r["status"] != "handled"], key=lambda x: x["received_at"], reverse=True)

    if tab == "unimportant":
        unimportant = [r for r in rows if row_in_bucket(r, "unimportant")]
        unimportant.sort(key=lambda x: x["received_at"], reverse=True)
        return unimportant

    if tab == "unscored":
        unscored = [r for r in rows if row_in_bucket(r, "unscored")]
        unscored.sort(key=lambda x: x["received_at"], reverse=True)
        return unscored

    if tab == "needs_scoring":
        needs_scoring = [r for r in rows if row_in_bucket(r, "needs_scoring")]
        needs_scoring.sort(key=lambda x: x["received_at"], reverse=True)
        return needs_scoring

    important = [r for r in rows if row_in_bucket(r, "important")]
    important.sort(key=lambda x: (x["final_score"], x["received_at"]), reverse=True)
    return important


@router.get("/")
def dashboard(
    request: Request,
    tab: str = Query(default="important", pattern="^(important|recent|snoozed|unimportant|unscored|needs_scoring)$"),
    db: Session = Depends(get_db),
    user=Depends(require_user),
):
    emails = _build_feed(db, user.id, tab)
    accounts = db.scalars(select(EmailAccount).where(EmailAccount.user_id == user.id)).all()

    status_counts = {
        "total": db.scalar(select(func.count(EmailItem.id)).where(EmailItem.user_id == user.id)) or 0,
        "scored": db.scalar(
            select(func.count(EmailScore.id)).join(EmailItem, EmailScore.email_item_id == EmailItem.id).where(EmailItem.user_id == user.id)
        )
        or 0,
    }
    status_counts["unscored"] = status_counts["total"] - status_counts["scored"]

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "tab": tab,
            "emails": emails,
            "accounts": accounts,
            "status_counts": status_counts,
        },
    )


@router.get("/admin/status")
def admin_status(request: Request, db: Session = Depends(get_db), user=Depends(require_user)):
    accounts = db.scalars(select(EmailAccount).where(EmailAccount.user_id == user.id)).all()
    counts = {
        "emails": db.scalar(select(func.count(EmailItem.id)).where(EmailItem.user_id == user.id)) or 0,
        "scored": db.scalar(
            select(func.count(EmailScore.id)).join(EmailItem, EmailScore.email_item_id == EmailItem.id).where(EmailItem.user_id == user.id)
        )
        or 0,
    }
    counts["unscored"] = counts["emails"] - counts["scored"]
    return templates.TemplateResponse(
        "admin_status.html",
        {
            "request": request,
            "accounts": accounts,
            "counts": counts,
        },
    )


@router.get("/health")
def healthcheck():
    return {"ok": True}


@router.get("/app")
def app_root_redirect():
    return RedirectResponse(url="/", status_code=302)
