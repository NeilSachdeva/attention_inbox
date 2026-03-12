from __future__ import annotations

import hashlib
import json
import logging
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models import EmailItem, EmailScore
from app.services.llm_client import score_email_with_llm
from app.services.text_clean import clean_for_llm

logger = logging.getLogger(__name__)
FALLBACK_WHY = "Could not classify; review manually."
Bucket = Literal["important", "unimportant", "needs_scoring", "unscored"]
HEURISTIC_MODEL_VERSION = "heuristic-v1"
OPENAI_MODEL_VERSION = "openai-v1"

REASON_CODES = {
    "deadline",
    "direct_question",
    "high_value_sender",
    "money",
    "meeting",
    "logistics",
    "approval",
    "followup_needed",
    "school",
    "work",
    "unclassified",
}

NEWSLETTER_DOMAINS = {
    "mailchimp.com",
    "substack.com",
    "newsletters",
    "mailer",
}

LOW_SIGNAL_SUBJECT_TERMS = {"unsubscribe", "newsletter", "sale", "deal", "promotion"}


class LLMScoreResult(BaseModel):
    importance_score: int = Field(ge=0, le=100)
    reason_codes: list[str]
    one_sentence_why: str = Field(min_length=1, max_length=160)
    next_step: Literal["reply", "schedule", "read_later", "ignore"]
    suggested_reply: str | None = None

    @field_validator("reason_codes")
    @classmethod
    def validate_reason_codes(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("reason_codes must not be empty")
        invalid = [code for code in value if code not in REASON_CODES]
        if invalid:
            raise ValueError(f"invalid reason codes: {invalid}")
        return value


def scoring_schema() -> dict:
    return LLMScoreResult.model_json_schema()


def make_content_hash(email: EmailItem) -> str:
    base = "|".join(
        [
            (email.sender_email or "").lower().strip(),
            (email.subject or "").strip(),
            (email.snippet or "").strip(),
        ]
    )
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def is_low_signal(email: EmailItem) -> bool:
    sender = (email.sender_email or "").lower()
    subject = (email.subject or "").lower()

    if any(domain in sender for domain in NEWSLETTER_DOMAINS):
        return True
    if any(term in subject for term in LOW_SIGNAL_SUBJECT_TERMS):
        return True
    labels = (email.labels_json or "").lower()
    return "category_promotions" in labels or "bulk" in labels


def _fallback_score() -> LLMScoreResult:
    return LLMScoreResult(
        importance_score=20,
        reason_codes=["unclassified"],
        one_sentence_why=FALLBACK_WHY,
        next_step="read_later",
        suggested_reply=None,
    )


def _email_payload(email: EmailItem) -> dict:
    return {
        "subject": email.subject,
        "sender_email": email.sender_email,
        "sender_name": email.sender_name,
        "received_at": email.received_at.isoformat(),
        "snippet": email.snippet,
        "body_text": clean_for_llm(email.body_text),
    }


def should_score(email: EmailItem, now: datetime | None = None) -> bool:
    now = now or datetime.now(UTC)

    if email.status == "handled":
        return False

    if email.snoozed_until and email.snoozed_until.replace(tzinfo=UTC) > now:
        return False

    is_recent = email.received_at.replace(tzinfo=UTC) >= now - timedelta(hours=48)
    if not email.is_unread and not is_recent:
        return False

    return True


def _percentile_threshold(values: list[int], quantile: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    idx = int((len(ordered) - 1) * quantile)
    return ordered[idx]


def compute_heuristic_thresholds(scores: list[int]) -> tuple[int, int]:
    if not scores:
        return (35, 65)
    low = _percentile_threshold(scores, 0.2)
    high = _percentile_threshold(scores, 0.8)
    # Heavy score ties can collapse percentile bands; keep a meaningful middle bucket.
    if high <= low + 5:
        low = min(low, 35)
        high = max(high, 65)
    return (low, high)


def classify_score_bucket(score: EmailScore | None, low_threshold: int, high_threshold: int) -> Bucket:
    if score is None:
        return "unscored"

    model_version = (score.model_version or "").lower()
    if score.one_sentence_why == FALLBACK_WHY:
        return "needs_scoring"

    if model_version.startswith("openai"):
        if score.llm_score >= 50 and score.next_step != "ignore":
            return "important"
        return "unimportant"

    # Heuristic model (or legacy rows) uses percentile-based confidence bands.
    if score.llm_score >= high_threshold:
        return "important"
    if score.llm_score <= low_threshold:
        return "unimportant"
    return "needs_scoring"


def _save_score(db: Session, email: EmailItem, content_hash: str, result: LLMScoreResult, model_version: str) -> EmailScore:
    existing = db.scalar(select(EmailScore).where(EmailScore.email_item_id == email.id))
    if existing:
        existing.content_hash = content_hash
        existing.llm_score = result.importance_score
        existing.reason_codes_json = json.dumps(result.reason_codes)
        existing.one_sentence_why = result.one_sentence_why
        existing.next_step = result.next_step
        existing.suggested_reply = result.suggested_reply
        existing.model_version = model_version
        existing.scored_at = datetime.utcnow()
        db.add(existing)
        return existing

    row = EmailScore(
        email_item_id=email.id,
        content_hash=content_hash,
        llm_score=result.importance_score,
        reason_codes_json=json.dumps(result.reason_codes),
        one_sentence_why=result.one_sentence_why,
        next_step=result.next_step,
        suggested_reply=result.suggested_reply,
        model_version=model_version,
        scored_at=datetime.utcnow(),
    )
    db.add(row)
    return row


def _clone_score(db: Session, email: EmailItem, content_hash: str, existing_hash_score: EmailScore) -> EmailScore:
    clone = LLMScoreResult(
        importance_score=existing_hash_score.llm_score,
        reason_codes=json.loads(existing_hash_score.reason_codes_json),
        one_sentence_why=existing_hash_score.one_sentence_why,
        next_step=existing_hash_score.next_step,
        suggested_reply=existing_hash_score.suggested_reply,
    )
    return _save_score(db, email, content_hash, clone, existing_hash_score.model_version)


def score_email_item(
    db: Session,
    email: EmailItem,
    model_version: str = HEURISTIC_MODEL_VERSION,
    scorer_mode: Literal["heuristic", "openai", "auto"] = "heuristic",
    force_rescore: bool = False,
    allow_fallback: bool = True,
) -> EmailScore | None:
    if not should_score(email):
        return None

    content_hash = make_content_hash(email)
    existing_for_email = db.scalar(select(EmailScore).where(EmailScore.email_item_id == email.id))
    if (
        not force_rescore
        and existing_for_email
        and existing_for_email.content_hash == content_hash
        and existing_for_email.one_sentence_why != FALLBACK_WHY
    ):
        return existing_for_email

    existing_for_hash = db.scalar(
        select(EmailScore)
        .where(and_(EmailScore.content_hash == content_hash, EmailScore.email_item_id != email.id))
        .order_by(EmailScore.scored_at.desc())
    )
    if existing_for_hash and not force_rescore:
        logger.info("Reusing cached score for email_item_id=%s", email.id)
        score = _clone_score(db, email, content_hash, existing_for_hash)
        db.commit()
        return score

    payload = _email_payload(email)
    result: LLMScoreResult | None = None

    for attempt in range(3):
        try:
            llm_output = score_email_with_llm(payload, scoring_schema(), mode=scorer_mode)
            result = LLMScoreResult.model_validate(llm_output)
            break
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Scoring attempt %s failed for email_item_id=%s: %s", attempt + 1, email.id, exc)
            payload["strict_json_retry"] = True
        except Exception as exc:  # noqa: BLE001
            logger.exception("LLM scoring failure for email_item_id=%s", email.id)
            if attempt == 2:
                break

    if result is None and allow_fallback:
        result = _fallback_score()
    if result is None:
        return None

    saved = _save_score(db, email, content_hash, result, model_version=model_version)
    db.commit()
    return saved


def score_unscored_items(
    db: Session,
    user_id: int,
    limit: int = 30,
    model_version: str = HEURISTIC_MODEL_VERSION,
) -> int:
    now = datetime.now(UTC)
    candidates = db.scalars(
        select(EmailItem)
        .outerjoin(EmailScore, EmailScore.email_item_id == EmailItem.id)
        .where(EmailItem.user_id == user_id)
        .where((EmailScore.id.is_(None)) | (EmailScore.one_sentence_why == FALLBACK_WHY))
        .order_by(EmailItem.received_at.desc())
        .limit(limit)
    ).all()

    scored = 0
    for email in candidates:
        if not should_score(email, now=now):
            continue
        if score_email_item(db, email, model_version=model_version, scorer_mode="heuristic"):
            scored += 1
    return scored


def score_needs_further_items_with_openai(db: Session, user_id: int, limit: int = 5) -> int:
    now = datetime.now(UTC)
    items = db.scalars(
        select(EmailItem)
        .where(EmailItem.user_id == user_id)
        .order_by(EmailItem.received_at.desc())
        .limit(500)
    ).all()

    score_map = {
        s.email_item_id: s
        for s in db.scalars(
            select(EmailScore).join(EmailItem, EmailScore.email_item_id == EmailItem.id).where(EmailItem.user_id == user_id)
        ).all()
    }

    heuristic_scores = []
    for item in items:
        score = score_map.get(item.id)
        if not score:
            continue
        if item.status == "handled":
            continue
        if item.snoozed_until and item.snoozed_until.replace(tzinfo=UTC) > now:
            continue
        model_version = (score.model_version or "").lower()
        if not model_version.startswith("openai"):
            heuristic_scores.append(score.llm_score)

    low_threshold, high_threshold = compute_heuristic_thresholds(heuristic_scores)

    candidates: list[EmailItem] = []
    for item in items:
        if item.status == "handled":
            continue
        if item.snoozed_until and item.snoozed_until.replace(tzinfo=UTC) > now:
            continue
        score = score_map.get(item.id)
        bucket = classify_score_bucket(score, low_threshold=low_threshold, high_threshold=high_threshold)
        if bucket == "needs_scoring":
            candidates.append(item)
        if len(candidates) >= limit:
            break

    scored = 0
    for item in candidates:
        if score_email_item(
            db,
            item,
            model_version=OPENAI_MODEL_VERSION,
            scorer_mode="openai",
            force_rescore=True,
            allow_fallback=False,
        ):
            scored += 1
    return scored
