from datetime import datetime

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.models import Base, EmailAccount, EmailItem, User
from app.services.sync import _upsert_email_item


def test_dedupe_on_external_message_id():
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(bind=engine)

    with Session(engine) as db:
        user = User(email="u@example.com")
        db.add(user)
        db.commit()
        db.refresh(user)

        account = EmailAccount(
            user_id=user.id,
            provider="gmail",
            account_label="Gmail",
            provider_user_id="u@example.com",
            refresh_token="enc",
        )
        db.add(account)
        db.commit()
        db.refresh(account)

        payload = {
            "external_message_id": "abc123",
            "external_thread_id": "t1",
            "subject": "Hello",
            "sender_email": "x@example.com",
            "sender_name": "X",
            "received_at": datetime.utcnow(),
            "snippet": "hi",
            "body_text": "hi",
            "is_unread": True,
            "labels_json": "[]",
            "link_back": "https://mail.google.com",
        }

        assert _upsert_email_item(db, account, payload) is True
        assert _upsert_email_item(db, account, payload) is False
        db.commit()

        count = len(db.scalars(select(EmailItem)).all())
        assert count == 1
