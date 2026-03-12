import pytest
from pydantic import ValidationError

from app.services.scoring import LLMScoreResult


def test_scoring_schema_accepts_valid_payload():
    row = LLMScoreResult.model_validate(
        {
            "importance_score": 82,
            "reason_codes": ["deadline", "work"],
            "one_sentence_why": "Deadline request from work contact.",
            "next_step": "reply",
            "suggested_reply": "I can deliver this by 3 PM.",
        }
    )
    assert row.importance_score == 82


def test_scoring_schema_rejects_invalid_payload():
    with pytest.raises(ValidationError):
        LLMScoreResult.model_validate(
            {
                "importance_score": 150,
                "reason_codes": ["not_real"],
                "one_sentence_why": "x",
                "next_step": "reply",
                "suggested_reply": None,
            }
        )
