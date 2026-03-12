from datetime import datetime, timedelta

from app.models import EmailItem, EmailScore, SenderProfile
from app.services.ranking import compute_final_score


def test_ranking_applies_unread_and_pinned_boosts():
    now = datetime.utcnow()
    email = EmailItem(
        id="1",
        user_id=1,
        account_id=1,
        provider="gmail",
        external_message_id="m1",
        subject="Need approval",
        sender_email="boss@example.com",
        received_at=now,
        is_unread=True,
        status="new",
    )
    score = EmailScore(
        email_item_id="1",
        content_hash="x",
        llm_score=50,
        reason_codes_json='["approval"]',
        one_sentence_why="Needs approval",
        next_step="reply",
        model_version="v1",
        scored_at=now,
    )
    profile = SenderProfile(user_id=1, sender_email="boss@example.com", is_pinned=True)

    final_score = compute_final_score(email, score, profile, now=now)
    assert final_score >= 75


def test_ranking_age_decay_caps_at_30():
    now = datetime.utcnow()
    email = EmailItem(
        id="1",
        user_id=1,
        account_id=1,
        provider="gmail",
        external_message_id="m1",
        subject="FYI",
        sender_email="x@example.com",
        received_at=now - timedelta(days=7),
        is_unread=False,
        status="new",
    )
    score = EmailScore(
        email_item_id="1",
        content_hash="x",
        llm_score=60,
        reason_codes_json='["followup_needed"]',
        one_sentence_why="Follow up",
        next_step="read_later",
        model_version="v1",
        scored_at=now,
    )

    final_score = compute_final_score(email, score, None, now=now)
    assert final_score == 30
