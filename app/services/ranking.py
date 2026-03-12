from __future__ import annotations

from datetime import UTC, datetime

from app.models import EmailItem, EmailScore, SenderProfile


def _to_utc_aware(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def compute_age_decay(received_at: datetime, now: datetime | None = None) -> int:
    now = _to_utc_aware(now or datetime.now(UTC))
    received_at = _to_utc_aware(received_at)
    age_hours = (now - received_at).total_seconds() / 3600
    if age_hours <= 24:
        return 0
    decay = int(age_hours - 24)
    return min(decay, 30)


def compute_final_score(
    email: EmailItem,
    score: EmailScore | None,
    sender_profile: SenderProfile | None,
    now: datetime | None = None,
) -> int:
    now = _to_utc_aware(now or datetime.now(UTC))
    total = score.llm_score if score else 20

    if email.is_unread:
        total += 10

    if sender_profile and sender_profile.is_pinned:
        total += 15

    if sender_profile and sender_profile.relationship == "work" and 9 <= now.hour <= 18:
        total += 5

    total -= compute_age_decay(email.received_at, now=now)
    total += (sender_profile.priority_weight or 0) if sender_profile else 0
    return total
