from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import EmailAccount
from app.routes.auth import require_user

router = APIRouter(prefix="/accounts", tags=["accounts"])
templates = Jinja2Templates(directory="app/templates")


@router.get("")
def accounts_page(request: Request, db: Session = Depends(get_db), user=Depends(require_user)):
    accounts = db.scalars(
        select(EmailAccount)
        .where(EmailAccount.user_id == user.id)
        .order_by(EmailAccount.created_at.desc())
    ).all()
    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "tab": "accounts",
            "emails": [],
            "accounts": accounts,
            "status_counts": {},
        },
    )


@router.post("/{account_id}/disconnect")
def disconnect_account(account_id: int, db: Session = Depends(get_db), user=Depends(require_user)):
    account = db.get(EmailAccount, account_id)
    if not account or account.user_id != user.id:
        raise HTTPException(status_code=404)
    account.is_active = False
    db.add(account)
    db.commit()
    return RedirectResponse(url="/accounts", status_code=303)


@router.post("/{account_id}/activate")
def activate_account(account_id: int, db: Session = Depends(get_db), user=Depends(require_user)):
    account = db.get(EmailAccount, account_id)
    if not account or account.user_id != user.id:
        raise HTTPException(status_code=404)
    account.is_active = True
    db.add(account)
    db.commit()
    return RedirectResponse(url="/accounts", status_code=303)
