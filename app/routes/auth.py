from __future__ import annotations

import secrets
from datetime import datetime, timedelta

import requests
from fastapi import APIRouter, Depends, Form, HTTPException, Request, status
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import EmailAccount, User
from app.services.crypto import encrypt_text
from app.services.gmail import build_gmail_auth_url, exchange_gmail_code, get_gmail_profile
from app.settings import get_settings

router = APIRouter(tags=["auth"])
templates = Jinja2Templates(directory="app/templates")


def get_current_user(request: Request, db: Session) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.get(User, user_id)


def require_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    return user


def ensure_default_user(db: Session) -> User:
    settings = get_settings()
    existing = db.scalar(select(User).where(User.email == settings.admin_email))
    if existing:
        return existing
    user = User(email=settings.admin_email)
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _token_expiry(token_data: dict) -> datetime | None:
    expires_in = token_data.get("expires_in")
    if not expires_in:
        return None
    return datetime.utcnow() + timedelta(seconds=int(expires_in) - 60)


@router.get("/login")
def login_page(request: Request, db: Session = Depends(get_db)):
    ensure_default_user(db)
    return templates.TemplateResponse("login.html", {"request": request, "error": None})


@router.post("/login")
def login_submit(
    request: Request,
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    if password != settings.app_password:
        return templates.TemplateResponse(
            "login.html",
            {"request": request, "error": "Invalid password"},
            status_code=401,
        )

    user = ensure_default_user(db)
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/login", status_code=303)


@router.get("/accounts/connect/gmail")
def connect_gmail(request: Request, user: User = Depends(require_user)):
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state
    request.session["oauth_provider"] = "gmail"
    return RedirectResponse(url=build_gmail_auth_url(state), status_code=302)


@router.get("/auth/gmail/callback")
def gmail_callback(request: Request, code: str, state: str, db: Session = Depends(get_db)):
    expected_state = request.session.get("oauth_state")
    if not expected_state or expected_state != state:
        raise HTTPException(status_code=400, detail="OAuth state mismatch")

    user = get_current_user(request, db)
    if not user:
        raise HTTPException(status_code=401, detail="Not logged in")

    try:
        token_data = exchange_gmail_code(code)
        access_token = token_data["access_token"]
        refresh_token = token_data.get("refresh_token")
        profile = get_gmail_profile(access_token)
    except requests.HTTPError as exc:
        response_text = exc.response.text if exc.response is not None else str(exc)
        raise HTTPException(status_code=400, detail=f"Gmail OAuth exchange failed: {response_text}") from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"Gmail OAuth flow failed: {exc}") from exc

    if not refresh_token:
        raise HTTPException(status_code=400, detail="No refresh token returned. Reconnect with consent.")
    provider_user_id = profile.get("emailAddress") or profile.get("email") or profile.get("messagesTotal")

    account = db.scalar(
        select(EmailAccount).where(
            EmailAccount.user_id == user.id,
            EmailAccount.provider == "gmail",
            EmailAccount.provider_user_id == str(provider_user_id),
        )
    )
    if not account:
        account = EmailAccount(
            user_id=user.id,
            provider="gmail",
            account_label=f"Gmail {profile.get('emailAddress', '')}".strip(),
            provider_user_id=str(provider_user_id),
            refresh_token=encrypt_text(refresh_token),
            access_token=encrypt_text(access_token),
            token_expiry=_token_expiry(token_data),
            is_active=True,
        )
    else:
        account.refresh_token = encrypt_text(refresh_token)
        account.access_token = encrypt_text(access_token)
        account.token_expiry = _token_expiry(token_data)
        account.is_active = True

    db.add(account)
    db.commit()
    request.session.pop("oauth_state", None)
    request.session.pop("oauth_provider", None)
    return RedirectResponse(url="/accounts", status_code=303)
