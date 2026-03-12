from __future__ import annotations

import html
import re

MAX_LLM_CHARS = 4000

QUOTE_PATTERNS = [
    re.compile(r"\nOn .+ wrote:\n", re.IGNORECASE | re.DOTALL),
    re.compile(r"\nFrom:.+\nSent:.+\nTo:.+\nSubject:.+", re.IGNORECASE | re.DOTALL),
]

SIGNATURE_PATTERNS = [
    re.compile(r"\n--\s*\n.*", re.DOTALL),
    re.compile(r"\nSent from my iPhone.*", re.IGNORECASE | re.DOTALL),
    re.compile(r"\nSent from my Android.*", re.IGNORECASE | re.DOTALL),
]

TAG_RE = re.compile(r"<[^>]+>")
WHITESPACE_RE = re.compile(r"\s+")


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    no_tags = TAG_RE.sub(" ", value)
    unescaped = html.unescape(no_tags)
    return WHITESPACE_RE.sub(" ", unescaped).strip()


def strip_quoted_replies(text: str) -> str:
    cleaned = text
    for pattern in QUOTE_PATTERNS:
        match = pattern.search(cleaned)
        if match:
            cleaned = cleaned[: match.start()]
    return cleaned.strip()


def strip_signature(text: str) -> str:
    cleaned = text
    for pattern in SIGNATURE_PATTERNS:
        match = pattern.search(cleaned)
        if match:
            cleaned = cleaned[: match.start()]
    return cleaned.strip()


def clean_for_llm(text: str | None, limit: int = MAX_LLM_CHARS) -> str:
    if not text:
        return ""
    out = strip_quoted_replies(text)
    out = strip_signature(out)
    out = WHITESPACE_RE.sub(" ", out).strip()
    if len(out) > limit:
        return out[:limit]
    return out


def build_snippet(body_text: str, provider_snippet: str | None = None) -> str:
    if provider_snippet:
        return provider_snippet.strip()[:300]
    return clean_for_llm(body_text, limit=300)
