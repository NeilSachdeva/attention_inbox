from __future__ import annotations

import json
import logging
import re
from typing import Any

import requests

from app.settings import get_settings

logger = logging.getLogger(__name__)


def _score_heuristic(payload: dict[str, Any]) -> dict[str, Any]:
    subject = (payload.get("subject") or "").lower()
    snippet = (payload.get("snippet") or "").lower()
    sender = (payload.get("sender_email") or "").lower()

    score = 15
    reasons: list[str] = []

    if "?" in snippet or "?" in subject:
        score += 20
        reasons.append("direct_question")
    if any(k in subject for k in ["deadline", "asap", "urgent", "today"]):
        score += 30
        reasons.append("deadline")
    if any(k in subject for k in ["important", "action required", "please respond"]):
        score += 25
        reasons.append("followup_needed")
    if any(k in subject for k in ["meeting", "calendar", "invite"]):
        score += 15
        reasons.append("meeting")
    if any(k in sender for k in ["boss", "manager", "prof", "teacher"]):
        score += 15
        reasons.append("high_value_sender")
    if any(k in snippet for k in ["approve", "approval"]):
        score += 15
        reasons.append("approval")
    if "unsubscribe" in snippet or "newsletter" in subject:
        score -= 20

    score = max(0, min(100, score))

    if score >= 65:
        next_step = "reply"
    elif score >= 50 and "meeting" in reasons:
        next_step = "schedule"
    elif score >= 45:
        next_step = "read_later"
    else:
        next_step = "ignore"

    reason_codes = reasons[:3] or ["followup_needed"]
    if score >= 65:
        why = f"Needs attention due to {', '.join(reason_codes)}."
    elif score >= 45:
        why = f"Worth reviewing soon due to {', '.join(reason_codes)}."
    else:
        why = "Likely low-priority or informational."
    why = why[:160]
    return {
        "importance_score": score,
        "reason_codes": reason_codes,
        "one_sentence_why": why,
        "next_step": next_step,
        "suggested_reply": None,
    }


def _extract_json(raw: str) -> str:
    raw = raw.strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.DOTALL)
    if fenced:
        return fenced.group(1)
    return raw


def score_email_with_llm(payload: dict[str, Any], schema_json: dict[str, Any], mode: str = "auto") -> dict[str, Any]:
    settings = get_settings()
    mode = mode.lower()
    if mode == "heuristic":
        return _score_heuristic(payload)
    if mode == "openai":
        if not settings.llm_api_key:
            raise RuntimeError("LLM_API_KEY is required for openai mode")
    elif settings.llm_provider.lower() == "mock" or not settings.llm_api_key:
        return _score_heuristic(payload)

    if mode == "openai" or settings.llm_provider.lower() == "openai":
        body = {
            "model": settings.llm_model,
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You classify email importance. Return JSON only matching the schema exactly. "
                        "Do not include markdown."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(payload),
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "email_score",
                    "schema": schema_json,
                    "strict": True,
                },
            },
        }
        response = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.llm_api_key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        raw = data["choices"][0]["message"]["content"]
        return json.loads(_extract_json(raw))

    logger.warning("Unknown LLM provider '%s', using heuristic scorer", settings.llm_provider)
    return _score_heuristic(payload)
