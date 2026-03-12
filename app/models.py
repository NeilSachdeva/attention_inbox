from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    accounts: Mapped[list[EmailAccount]] = relationship(back_populates="user", cascade="all, delete-orphan")


class EmailAccount(Base):
    __tablename__ = "email_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    account_label: Mapped[str] = mapped_column(String(128), nullable=False)
    provider_user_id: Mapped[str] = mapped_column(String(255), nullable=False)
    refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    access_token: Mapped[str | None] = mapped_column(Text)
    token_expiry: Mapped[datetime | None] = mapped_column(DateTime)
    last_sync_cursor: Mapped[str | None] = mapped_column(String(255))
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    user: Mapped[User] = relationship(back_populates="accounts")


class EmailItem(Base):
    __tablename__ = "email_items"
    __table_args__ = (
        UniqueConstraint("account_id", "external_message_id", name="uq_account_external_message"),
        Index("idx_email_items_user_received", "user_id", "received_at"),
        Index("idx_email_items_user_status_snooze", "user_id", "status", "snoozed_until"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    account_id: Mapped[int] = mapped_column(ForeignKey("email_accounts.id"), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_message_id: Mapped[str] = mapped_column(String(255), nullable=False)
    external_thread_id: Mapped[str | None] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(512), nullable=False, default="(no subject)")
    sender_email: Mapped[str] = mapped_column(String(320), nullable=False)
    sender_name: Mapped[str | None] = mapped_column(String(255))
    received_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    snippet: Mapped[str | None] = mapped_column(String(1024))
    body_text: Mapped[str | None] = mapped_column(Text)
    is_unread: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    labels_json: Mapped[str | None] = mapped_column(Text)
    link_back: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="new", nullable=False)
    snoozed_until: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    score: Mapped[EmailScore | None] = relationship(back_populates="email_item", uselist=False, cascade="all, delete-orphan")


class EmailScore(Base):
    __tablename__ = "email_scores"
    __table_args__ = (Index("idx_email_scores_llm", "llm_score"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email_item_id: Mapped[str] = mapped_column(ForeignKey("email_items.id"), unique=True, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    llm_score: Mapped[int] = mapped_column(Integer, nullable=False)
    reason_codes_json: Mapped[str] = mapped_column(Text, nullable=False)
    one_sentence_why: Mapped[str] = mapped_column(String(200), nullable=False)
    next_step: Mapped[str] = mapped_column(String(32), nullable=False)
    suggested_reply: Mapped[str | None] = mapped_column(Text)
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    scored_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    email_item: Mapped[EmailItem] = relationship(back_populates="score")


class SenderProfile(Base):
    __tablename__ = "sender_profiles"
    __table_args__ = (
        UniqueConstraint("user_id", "sender_email", name="uq_user_sender"),
        Index("idx_sender_profiles_user_sender", "user_id", "sender_email"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    sender_email: Mapped[str] = mapped_column(String(320), nullable=False)
    relationship: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    priority_weight: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_pinned: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
