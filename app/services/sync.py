from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import EmailAccount, EmailItem
from app.services.crypto import decrypt_text, encrypt_text
from app.services.gmail import fetch_gmail_messages, refresh_gmail_access_token
from app.services.scoring import score_unscored_items
from app.settings import get_settings

logger = logging.getLogger(__name__)


def _parse_token_expiry(token_payload: dict) -> datetime | None:
    expires_in = token_payload.get("expires_in")
    if not expires_in:
        return None
    return datetime.utcnow() + timedelta(seconds=int(expires_in) - 60)


def _ensure_access_token(db: Session, account: EmailAccount) -> str:
    now = datetime.utcnow()
    access_token = decrypt_text(account.access_token)
    refresh_token = decrypt_text(account.refresh_token)

    if access_token and account.token_expiry and account.token_expiry > now:
        return access_token

    if not refresh_token:
        raise RuntimeError(f"Missing refresh token for account_id={account.id}")

    if account.provider == "gmail":
        token_payload = refresh_gmail_access_token(refresh_token)
    else:
        raise RuntimeError(f"Unknown provider {account.provider}")

    new_access = token_payload.get("access_token")
    if not new_access:
        raise RuntimeError(f"Refresh token flow failed for account_id={account.id}")

    account.access_token = encrypt_text(new_access)
    if token_payload.get("refresh_token"):
        account.refresh_token = encrypt_text(token_payload["refresh_token"])
    account.token_expiry = _parse_token_expiry(token_payload)
    db.add(account)
    db.commit()
    db.refresh(account)
    return new_access


def _upsert_email_item(db: Session, account: EmailAccount, payload: dict) -> bool:
    existing = db.scalar(
        select(EmailItem).where(
            EmailItem.account_id == account.id,
            EmailItem.external_message_id == payload["external_message_id"],
        )
    )
    if existing:
        existing.subject = payload["subject"]
        existing.sender_email = payload["sender_email"]
        existing.sender_name = payload.get("sender_name")
        existing.received_at = payload["received_at"]
        existing.snippet = payload.get("snippet")
        existing.body_text = payload.get("body_text")
        existing.is_unread = payload.get("is_unread", existing.is_unread)
        existing.labels_json = payload.get("labels_json")
        existing.link_back = payload.get("link_back")
        db.add(existing)
        return False

    item = EmailItem(
        user_id=account.user_id,
        account_id=account.id,
        provider=account.provider,
        external_message_id=payload["external_message_id"],
        external_thread_id=payload.get("external_thread_id"),
        subject=payload.get("subject") or "(no subject)",
        sender_email=payload.get("sender_email") or "unknown@example.com",
        sender_name=payload.get("sender_name"),
        received_at=payload["received_at"],
        snippet=payload.get("snippet"),
        body_text=payload.get("body_text"),
        is_unread=payload.get("is_unread", True),
        labels_json=payload.get("labels_json"),
        link_back=payload.get("link_back"),
        status="new",
    )
    db.add(item)
    return True


def sync_account(db: Session, account: EmailAccount) -> dict[str, int]:
    logger.info("sync start account_id=%s provider=%s", account.id, account.provider)
    access_token = _ensure_access_token(db, account)

    if account.provider == "gmail":
        items, next_cursor = fetch_gmail_messages(
            access_token,
            unread_window_days=get_settings().unread_window_days,
            page_token=account.last_sync_cursor,
        )
    else:
        raise RuntimeError(f"Unsupported provider={account.provider}")

    inserted = 0
    for payload in items:
        inserted += 1 if _upsert_email_item(db, account, payload) else 0

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        logger.warning("Integrity conflict during sync account_id=%s", account.id)

    account.last_sync_at = datetime.utcnow()
    account.last_sync_cursor = next_cursor
    db.add(account)
    db.commit()

    scored = score_unscored_items(db, user_id=account.user_id, limit=30)
    logger.info(
        "sync end account_id=%s fetched=%s new=%s scored=%s",
        account.id,
        len(items),
        inserted,
        scored,
    )
    return {"fetched": len(items), "new": inserted, "scored": scored}


def sync_all_accounts(db: Session) -> dict[str, int]:
    totals = {"accounts": 0, "fetched": 0, "new": 0, "scored": 0}
    accounts = db.scalars(
        select(EmailAccount).where(
            EmailAccount.is_active.is_(True),
            EmailAccount.provider == "gmail",
        )
    ).all()
    for account in accounts:
        totals["accounts"] += 1
        try:
            result = sync_account(db, account)
            totals["fetched"] += result["fetched"]
            totals["new"] += result["new"]
            totals["scored"] += result["scored"]
        except Exception:  # noqa: BLE001
            logger.exception("sync failure account_id=%s", account.id)
    return totals
