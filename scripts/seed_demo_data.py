from __future__ import annotations

import random
from datetime import datetime, timedelta

from sqlalchemy import select

from app.db import SessionLocal, engine
from app.models import Base, EmailAccount, EmailItem, SenderProfile
from app.routes.auth import ensure_default_user
from app.services.crypto import encrypt_text
from app.services.scoring import score_email_item

SUBJECTS = [
    "Quick question on deadline",
    "Team meeting moved",
    "Invoice approval needed",
    "Newsletter: weekly digest",
    "Can you review this?",
    "Follow-up from yesterday",
]

SENDERS = [
    ("manager@example.com", "Team Manager"),
    ("professor@school.edu", "Professor Kim"),
    ("billing@vendor.com", "Vendor Billing"),
    ("news@newsletter.example", "Weekly News"),
]


def main() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        user = ensure_default_user(db)

        gmail = db.scalar(
            select(EmailAccount).where(
                EmailAccount.user_id == user.id,
                EmailAccount.provider == "gmail",
                EmailAccount.provider_user_id == "demo@gmail.com",
            )
        )
        if not gmail:
            gmail = EmailAccount(
                user_id=user.id,
                provider="gmail",
                account_label="Demo Gmail",
                provider_user_id="demo@gmail.com",
                refresh_token=encrypt_text("demo-refresh"),
                access_token=encrypt_text("demo-access"),
                is_active=False,
            )
            db.add(gmail)

        db.commit()
        db.refresh(gmail)

        for i in range(18):
            sender_email, sender_name = random.choice(SENDERS)
            subject = random.choice(SUBJECTS)
            provider_account = gmail
            item = EmailItem(
                user_id=user.id,
                account_id=provider_account.id,
                provider=provider_account.provider,
                external_message_id=f"demo-{provider_account.provider}-{i}",
                external_thread_id=f"thread-{i//2}",
                subject=subject,
                sender_email=sender_email,
                sender_name=sender_name,
                received_at=datetime.utcnow() - timedelta(hours=i * 2),
                snippet=f"Demo snippet for {subject}",
                body_text=f"Hello, this is demo email #{i}. {subject}",
                is_unread=i % 3 != 0,
                labels_json="[]",
                link_back="https://example.com/mail/demo",
                status="new",
            )
            db.add(item)

        db.commit()

        for email in db.scalars(select(EmailItem).where(EmailItem.user_id == user.id)).all():
            score_email_item(db, email)

        manager = db.scalar(
            select(SenderProfile).where(
                SenderProfile.user_id == user.id,
                SenderProfile.sender_email == "manager@example.com",
            )
        )
        if not manager:
            manager = SenderProfile(
                user_id=user.id,
                sender_email="manager@example.com",
                relationship="work",
                priority_weight=5,
                is_pinned=True,
            )
            db.add(manager)
            db.commit()

        print("Demo data seeded.")


if __name__ == "__main__":
    main()
