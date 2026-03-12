from datetime import datetime

from app.models import EmailScore
from app.services.scoring import classify_score_bucket, compute_heuristic_thresholds


def test_thresholds_do_not_collapse_with_tied_scores():
    low, high = compute_heuristic_thresholds([15] * 20)
    assert low < high
    assert high >= 65


def test_bucket_classification_for_heuristic_scores():
    low, high = 20, 70
    assert classify_score_bucket(None, low, high) == "unscored"

    mid = EmailScore(
        email_item_id="1",
        content_hash="x",
        llm_score=50,
        reason_codes_json='["followup_needed"]',
        one_sentence_why="Worth reviewing soon.",
        next_step="read_later",
        model_version="heuristic-v1",
        scored_at=datetime.utcnow(),
    )
    assert classify_score_bucket(mid, low, high) == "needs_scoring"

    hi = EmailScore(
        email_item_id="2",
        content_hash="x",
        llm_score=75,
        reason_codes_json='["deadline"]',
        one_sentence_why="Needs attention.",
        next_step="reply",
        model_version="heuristic-v1",
        scored_at=datetime.utcnow(),
    )
    assert classify_score_bucket(hi, low, high) == "important"
