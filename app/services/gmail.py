from __future__ import annotations

import base64
import logging
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlencode

import requests

from app.services.text_clean import build_snippet, clean_for_llm, html_to_text
from app.settings import get_settings

logger = logging.getLogger(__name__)

GMAIL_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GMAIL_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API_BASE = "https://gmail.googleapis.com/gmail/v1/users/me"
GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]


def build_gmail_auth_url(state: str) -> str:
    settings = get_settings()
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": f"{settings.base_url}/auth/gmail/callback",
        "response_type": "code",
        "scope": " ".join(GMAIL_SCOPES),
        "access_type": "offline",
        "include_granted_scopes": "true",
        "prompt": "consent",
        "state": state,
    }
    return f"{GMAIL_AUTH_URL}?{urlencode(params)}"


def exchange_gmail_code(code: str) -> dict[str, Any]:
    settings = get_settings()
    payload = {
        "code": code,
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "redirect_uri": f"{settings.base_url}/auth/gmail/callback",
        "grant_type": "authorization_code",
    }
    response = requests.post(GMAIL_TOKEN_URL, data=payload, timeout=20)
    response.raise_for_status()
    return response.json()


def refresh_gmail_access_token(refresh_token: str) -> dict[str, Any]:
    settings = get_settings()
    payload = {
        "client_id": settings.google_client_id,
        "client_secret": settings.google_client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    response = requests.post(GMAIL_TOKEN_URL, data=payload, timeout=20)
    response.raise_for_status()
    return response.json()


def _decode_base64(value: str | None) -> str:
    if not value:
        return ""
    pad = len(value) % 4
    if pad:
        value += "=" * (4 - pad)
    decoded = base64.urlsafe_b64decode(value.encode("utf-8"))
    return decoded.decode("utf-8", errors="ignore")


def _header_map(headers: list[dict[str, str]]) -> dict[str, str]:
    return {h.get("name", "").lower(): h.get("value", "") for h in headers}


def _extract_body(payload: dict[str, Any]) -> str:
    body = _decode_base64(payload.get("body", {}).get("data"))
    if body:
        return body

    parts = payload.get("parts") or []
    for part in parts:
        mime_type = part.get("mimeType", "")
        if mime_type == "text/plain":
            text = _decode_base64(part.get("body", {}).get("data"))
            if text:
                return text

    for part in parts:
        mime_type = part.get("mimeType", "")
        if mime_type == "text/html":
            html_body = _decode_base64(part.get("body", {}).get("data"))
            if html_body:
                return html_to_text(html_body)

    return ""


def _parse_sender(from_header: str) -> tuple[str, str | None]:
    if "<" in from_header and ">" in from_header:
        name = from_header.split("<", 1)[0].strip().strip('"')
        email = from_header.split("<", 1)[1].split(">", 1)[0].strip().lower()
        return email, name or None
    return from_header.strip().lower(), None


def get_gmail_profile(access_token: str) -> dict[str, Any]:
    response = requests.get(
        f"{GMAIL_API_BASE}/profile",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=20,
    )
    response.raise_for_status()
    return response.json()


def fetch_gmail_messages(
    access_token: str,
    unread_window_days: int = 14,
    page_token: str | None = None,
    max_results: int = 25,
) -> tuple[list[dict[str, Any]], str | None]:
    query = f"is:unread newer_than:{unread_window_days}d"
    params = {
        "q": query,
        "maxResults": max_results,
    }
    if page_token:
        params["pageToken"] = page_token

    response = requests.get(
        f"{GMAIL_API_BASE}/messages",
        headers={"Authorization": f"Bearer {access_token}"},
        params=params,
        timeout=20,
    )
    response.raise_for_status()
    data = response.json()

    out: list[dict[str, Any]] = []
    for row in data.get("messages", []):
        msg_id = row.get("id")
        if not msg_id:
            continue
        msg_response = requests.get(
            f"{GMAIL_API_BASE}/messages/{msg_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"format": "full"},
            timeout=20,
        )
        msg_response.raise_for_status()
        msg = msg_response.json()

        payload = msg.get("payload") or {}
        headers = _header_map(payload.get("headers", []))
        sender_email, sender_name = _parse_sender(headers.get("from", "unknown@example.com"))
        raw_date = headers.get("date")
        if raw_date:
            received = parsedate_to_datetime(raw_date)
            if received.tzinfo is None:
                received = received.replace(tzinfo=UTC)
        else:
            internal_ms = int(msg.get("internalDate", "0"))
            received = datetime.fromtimestamp(internal_ms / 1000, tz=UTC)

        body_text = clean_for_llm(_extract_body(payload), limit=20000)
        snippet = build_snippet(body_text, msg.get("snippet"))

        out.append(
            {
                "provider": "gmail",
                "external_message_id": msg.get("id"),
                "external_thread_id": msg.get("threadId"),
                "subject": headers.get("subject") or "(no subject)",
                "sender_email": sender_email,
                "sender_name": sender_name,
                "received_at": received.astimezone(UTC).replace(tzinfo=None),
                "snippet": snippet,
                "body_text": body_text[:20000],
                "is_unread": "UNREAD" in (msg.get("labelIds") or []),
                "labels_json": str(msg.get("labelIds") or []),
                "link_back": f"https://mail.google.com/mail/u/0/#all/{msg.get('id')}",
            }
        )

    return out, data.get("nextPageToken")
