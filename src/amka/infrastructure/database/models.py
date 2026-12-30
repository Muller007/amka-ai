"""PostgreSQL persistence schema. Changes must have reviewed Alembic revisions."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def identifier():
    return mapped_column(Uuid, primary_key=True, default=uuid4)


def timestamp():
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class User(Base):
    __tablename__ = "amka_users"
    id: Mapped[UUID] = identifier()
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    preferred_locale: Mapped[str] = mapped_column(
        String(16), default="en-ZA", nullable=False
    )
    created_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint("status IN ('active','disabled')", name="ck_user_status"),
    )


class Business(Base):
    __tablename__ = "amka_businesses"
    id: Mapped[UUID] = identifier()
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    business_type: Mapped[str] = mapped_column(String(80), nullable=False)
    country_code: Mapped[str] = mapped_column(String(2), default="ZA", nullable=False)
    base_currency: Mapped[str] = mapped_column(String(3), default="ZAR", nullable=False)
    timezone: Mapped[str] = mapped_column(
        String(64), default="Africa/Johannesburg", nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    created_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint(
            "country_code = 'ZA' AND base_currency = 'ZAR' AND timezone = 'Africa/Johannesburg'",
            name="ck_business_pilot",
        ),
        CheckConstraint("status IN ('active','disabled')", name="ck_business_status"),
    )


class Membership(Base):
    __tablename__ = "amka_memberships"
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), primary_key=True
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    access_generation: Mapped[UUID] = mapped_column(
        Uuid, nullable=False, server_default=func.gen_random_uuid()
    )
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    created_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint(
            "role IN ('owner','editor','viewer')", name="ck_membership_role"
        ),
        CheckConstraint("status IN ('active','disabled')", name="ck_membership_status"),
        Index("ix_membership_user_status", "user_id", "status"),
    )


class MessagingIdentity(Base):
    __tablename__ = "amka_messaging_identities"
    id: Mapped[UUID] = identifier()
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_subject_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    link_generation: Mapped[UUID | None] = mapped_column(Uuid)
    link_membership_generation: Mapped[UUID | None] = mapped_column(Uuid)
    link_notice_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("amka_consent_records.id", name="fk_messaging_link_notice")
    )
    link_consent_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("amka_consent_records.id", name="fk_messaging_link_consent")
    )
    selected_business_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("amka_businesses.id", name="fk_messaging_selected_business")
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_subject_hash", name="uq_provider_subject"
        ),
    )


class InboundMessage(Base):
    __tablename__ = "amka_inbound_messages"
    id: Mapped[UUID] = identifier()
    provider: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    identity_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("amka_messaging_identities.id")
    )
    received_at: Mapped[datetime] = timestamp()
    state: Mapped[str] = mapped_column(String(20), default="received", nullable=False)
    disposition: Mapped[str | None] = mapped_column(String(40))
    correlation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    __table_args__ = (
        UniqueConstraint(
            "provider", "provider_event_id", name="uq_inbound_provider_event"
        ),
        CheckConstraint(
            "state IN ('received','processing','processed','failed')",
            name="ck_inbound_state",
        ),
    )


class ConsentRecord(Base):
    __tablename__ = "amka_consent_records"
    id: Mapped[UUID] = identifier()
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    purpose: Mapped[str] = mapped_column(String(80), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(40), nullable=False)
    captured_at: Mapped[datetime] = timestamp()
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index(
            "uq_active_consent_version",
            "user_id",
            "purpose",
            "notice_version",
            unique=True,
            postgresql_where=withdrawn_at.is_(None),
        ),
        CheckConstraint(
            "withdrawn_at IS NULL OR withdrawn_at >= captured_at",
            name="ck_consent_withdrawal",
        ),
    )


class Proposal(Base):
    __tablename__ = "amka_transaction_proposals"
    id: Mapped[UUID] = identifier()
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    client_request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    direction: Mapped[str] = mapped_column(String(7), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    time_precision: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="timestamp"
    )
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    created_at: Mapped[datetime] = timestamp()
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    __table_args__ = (
        CheckConstraint(
            "time_precision IN ('date','timestamp')", name="ck_proposal_time_precision"
        ),
        UniqueConstraint(
            "business_id", "actor_id", "client_request_id", name="uq_proposal_request"
        ),
        UniqueConstraint("id", "business_id", name="uq_proposal_business"),
        CheckConstraint(
            "direction IN ('income','expense') AND amount > 0 AND amount <= 999999999999999.9999 AND currency = 'ZAR'",
            name="ck_proposal_money",
        ),
        CheckConstraint(
            "state IN ('pending','confirmed','rejected')", name="ck_proposal_state"
        ),
        CheckConstraint("source IN ('web','whatsapp')", name="ck_proposal_source"),
        CheckConstraint(
            "length(trim(description)) > 0", name="ck_proposal_description"
        ),
        Index("ix_proposal_business_state", "business_id", "state"),
    )


class FinancialTransaction(Base):
    __tablename__ = "amka_financial_transactions"
    id: Mapped[UUID] = identifier()
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    proposal_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, unique=True)
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    direction: Mapped[str] = mapped_column(String(7), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(19, 4), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    recorded_at: Mapped[datetime] = timestamp()
    time_precision: Mapped[str] = mapped_column(
        String(16), nullable=False, server_default="timestamp"
    )
    description: Mapped[str] = mapped_column(String(240), nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    __table_args__ = (
        CheckConstraint(
            "time_precision IN ('date','timestamp')",
            name="ck_transaction_time_precision",
        ),
        UniqueConstraint("id", "business_id", name="uq_transaction_business"),
        ForeignKeyConstraint(
            ["proposal_id", "business_id"],
            ["amka_transaction_proposals.id", "amka_transaction_proposals.business_id"],
            name="fk_transaction_proposal_business",
        ),
        CheckConstraint(
            "direction IN ('income','expense') AND amount > 0 AND amount <= 999999999999999.9999 AND currency = 'ZAR'",
            name="ck_transaction_money",
        ),
        CheckConstraint("source IN ('web','whatsapp')", name="ck_transaction_source"),
        Index("ix_transaction_business_occurred", "business_id", "occurred_at"),
    )


class Adjustment(Base):
    __tablename__ = "amka_transaction_adjustments"
    id: Mapped[UUID] = identifier()
    transaction_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    request_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str] = mapped_column(String(240), nullable=False)
    direction: Mapped[str | None] = mapped_column(String(7))
    amount: Mapped[Decimal | None] = mapped_column(Numeric(19, 4))
    currency: Mapped[str | None] = mapped_column(String(3))
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    description: Mapped[str | None] = mapped_column(String(240))
    recorded_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        ForeignKeyConstraint(
            ["transaction_id", "business_id"],
            [
                "amka_financial_transactions.id",
                "amka_financial_transactions.business_id",
            ],
            name="fk_adjustment_transaction_business",
        ),
        UniqueConstraint("transaction_id", "sequence", name="uq_adjustment_sequence"),
        UniqueConstraint(
            "transaction_id", "actor_id", "request_id", name="uq_adjustment_request"
        ),
        CheckConstraint(
            "sequence > 0 AND length(trim(reason)) > 0",
            name="ck_adjustment_sequence_reason",
        ),
        CheckConstraint(
            "(kind = 'void' AND direction IS NULL AND amount IS NULL AND currency IS NULL AND occurred_at IS NULL AND description IS NULL) OR "
            "(kind = 'correct' AND direction IS NOT NULL AND direction IN ('income','expense') AND amount IS NOT NULL AND amount > 0 AND amount <= 999999999999999.9999 AND currency IS NOT NULL AND currency = 'ZAR' AND occurred_at IS NOT NULL AND description IS NOT NULL AND length(trim(description)) > 0)",
            name="ck_adjustment_replacement",
        ),
        Index(
            "ix_adjustment_business_transaction",
            "business_id",
            "transaction_id",
            "sequence",
        ),
    )


class AuditEvent(Base):
    __tablename__ = "amka_audit_events"
    id: Mapped[UUID] = identifier()
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    actor_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    correlation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    recorded_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        Index("ix_audit_business_recorded", "business_id", "recorded_at"),
    )


class OutboxEvent(Base):
    __tablename__ = "amka_outbox_events"
    id: Mapped[UUID] = identifier()
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    state: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = timestamp()
    available_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        UniqueConstraint("event_type", "resource_id", name="uq_outbox_resource_event"),
        CheckConstraint(
            "state IN ('pending','processing','sent','failed') AND attempts >= 0",
            name="ck_outbox_state",
        ),
        Index("ix_outbox_available", "state", "available_at"),
    )


class AuthIdentity(Base):
    __tablename__ = "amka_auth_identities"
    id: Mapped[UUID] = identifier()
    issuer: Mapped[str] = mapped_column(String(512), nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    linked_at: Mapped[datetime] = timestamp()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint("issuer", "subject", name="uq_auth_issuer_subject"),
        Index("ix_auth_identity_user", "user_id"),
    )


class AuthSession(Base):
    __tablename__ = "amka_auth_sessions"
    id: Mapped[UUID] = identifier()
    identity_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_auth_identities.id"), nullable=False
    )
    session_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = timestamp()
    last_seen_at: Mapped[datetime] = timestamp()
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        UniqueConstraint(
            "identity_id", "session_hash", name="uq_auth_session_reference"
        ),
    )


class IdentityAuditEvent(Base):
    __tablename__ = "amka_identity_audit_events"
    id: Mapped[UUID] = identifier()
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(48), nullable=False)
    resource_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    correlation_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    recorded_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        Index("ix_identity_audit_user_recorded", "user_id", "recorded_at"),
    )


class BusinessCreation(Base):
    __tablename__ = "amka_business_creations"
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), primary_key=True)
    request_id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), unique=True, nullable=False
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class BusinessInvitation(Base):
    __tablename__ = "amka_business_invitations"
    id: Mapped[UUID] = identifier()
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    created_by: Mapped[UUID] = mapped_column(
        ForeignKey("amka_users.id"), nullable=False
    )
    recipient_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_users.id"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = timestamp()
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    redeemed_by: Mapped[UUID | None] = mapped_column(ForeignKey("amka_users.id"))
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("role IN ('editor','viewer')", name="ck_invitation_role"),
        CheckConstraint(
            "(redeemed_at IS NULL) = (redeemed_by IS NULL)",
            name="ck_invitation_redemption",
        ),
        Index("ix_invitation_business", "business_id", "created_at"),
    )


class WhatsAppLinkChallenge(Base):
    __tablename__ = "amka_whatsapp_link_challenges"
    id: Mapped[UUID] = identifier()
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    session_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_auth_sessions.id"), nullable=False
    )
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    consent_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    membership_generation: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    subject_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = timestamp()
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index("ix_whatsapp_challenge_user_created", "user_id", "created_at"),
        CheckConstraint("expires_at > created_at", name="ck_whatsapp_challenge_expiry"),
        CheckConstraint(
            "completed_at IS NULL OR invalidated_at IS NULL",
            name="ck_whatsapp_challenge_terminal",
        ),
    )


class InboundPayload(Base):
    """Encrypted, expiring work item. Deleting payload leaves event-ID tombstone."""

    __tablename__ = "amka_inbound_payloads"
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_inbound_messages.id"), primary_key=True
    )
    identity_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_messaging_identities.id"), nullable=False
    )
    generation: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    consent_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_id: Mapped[str] = mapped_column(String(40), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    lease_id: Mapped[UUID | None] = mapped_column(Uuid)
    leased_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint(
            "attempts >= 0 AND attempts <= 3", name="ck_inbound_payload_attempts"
        ),
        CheckConstraint(
            "(lease_id IS NULL) = (leased_until IS NULL)",
            name="ck_inbound_payload_lease",
        ),
        Index("ix_inbound_payload_ready", "available_at", "leased_until"),
        Index("ix_inbound_payload_expiry", "expires_at"),
        Index("ix_inbound_payload_user", "user_id"),
    )


class CaptureDraft(Base):
    __tablename__ = "amka_capture_drafts"
    id: Mapped[UUID] = identifier()
    origin_message_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_inbound_messages.id"), unique=True, nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    identity_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_messaging_identities.id"), nullable=False
    )
    generation: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    consent_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    ai_consent_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("amka_consent_records.id")
    )
    review_ref: Mapped[UUID] = mapped_column(
        Uuid, nullable=False, unique=True, default=uuid4
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    fields: Mapped[dict] = mapped_column(JSONB, nullable=False)
    clarification_field: Mapped[str | None] = mapped_column(String(16))
    created_at: Mapped[datetime] = timestamp()
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    transaction_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("amka_financial_transactions.id"), unique=True
    )
    __table_args__ = (
        CheckConstraint(
            "state IN ('clarification','pending','confirmed','rejected','expired')",
            name="ck_capture_state",
        ),
        CheckConstraint(
            "(state = 'confirmed') = (transaction_id IS NOT NULL)",
            name="ck_capture_confirmed",
        ),
        CheckConstraint(
            "(state = 'clarification') = (clarification_field IS NOT NULL)",
            name="ck_capture_clarification",
        ),
        CheckConstraint(
            "clarification_field IS NULL OR clarification_field IN ('direction','amount','date','description')",
            name="ck_capture_field",
        ),
        Index(
            "ix_capture_actor_business_created", "user_id", "business_id", "created_at"
        ),
        Index("ix_capture_state_expiry", "state", "expires_at"),
    )


class CaptureOutcome(Base):
    """Safe outcome reference for later outbound renderer, no model/text payload."""

    __tablename__ = "amka_capture_outcomes"
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_inbound_messages.id"), primary_key=True
    )
    draft_id: Mapped[UUID | None] = mapped_column(ForeignKey("amka_capture_drafts.id"))
    review_ref: Mapped[UUID | None] = mapped_column(Uuid)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    identity_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_messaging_identities.id"), nullable=False
    )
    generation: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    consent_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    outcome: Mapped[str] = mapped_column(String(40), nullable=False)
    report_start: Mapped[date | None] = mapped_column(Date)
    report_end: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint(
            "(outcome = 'summary_requested' AND report_start IS NOT NULL AND report_end IS NOT NULL AND report_end > report_start AND report_end - report_start <= 31) OR "
            "(outcome <> 'summary_requested' AND report_start IS NULL AND report_end IS NULL)",
            name="ck_capture_report_period",
        ),
    )


class OutboundReply(Base):
    """Delivery metadata only: no destination, reply text or credentials."""

    __tablename__ = "amka_outbound_replies"
    outbox_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_outbox_events.id"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(20), nullable=False)
    claimed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    checked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    provider_sid: Mapped[str | None] = mapped_column(String(34), unique=True)
    reason: Mapped[str | None] = mapped_column(String(40))
    __table_args__ = (
        CheckConstraint(
            "state IN ('working','retry_wait','accepted','delivered','read','failed','suppressed','uncertain')",
            name="ck_outbound_reply_state",
        ),
        CheckConstraint(
            "state NOT IN ('accepted','delivered','read') OR provider_sid IS NOT NULL",
            name="ck_outbound_reply_sid",
        ),
        Index("ix_outbound_reply_check", "state", "checked_at"),
    )


class AIExtractionAttempt(Base):
    """Cost/privacy reservation: record one permitted attempt, never its prompt or response."""

    __tablename__ = "amka_ai_extraction_attempts"
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_inbound_messages.id"), primary_key=True
    )
    attempt: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("amka_users.id"), nullable=False)
    consent_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    created_at: Mapped[datetime] = timestamp()
    __table_args__ = (
        CheckConstraint("attempt BETWEEN 1 AND 3", name="ck_ai_attempt_range"),
        Index("ix_ai_attempt_user_created", "user_id", "created_at"),
        Index("ix_ai_attempt_created", "created_at"),
    )


class ReportExport(Base):
    __tablename__ = "amka_report_exports"
    id: Mapped[UUID] = identifier()
    business_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_businesses.id"), nullable=False
    )
    requester_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_users.id"), nullable=False
    )
    request_key: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    membership_generation: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("amka_consent_records.id"), nullable=False
    )
    start: Mapped[date] = mapped_column("period_start", Date, nullable=False)
    end: Mapped[date] = mapped_column("period_end", Date, nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    payload: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    failure_code: Mapped[str | None] = mapped_column(String(24))
    __table_args__ = (
        UniqueConstraint(
            "business_id", "requester_id", "request_key", name="uq_export_request"
        ),
        CheckConstraint(
            "period_end > period_start AND period_end - period_start <= 366",
            name="ck_export_period",
        ),
        CheckConstraint("expires_at > created_at", name="ck_export_expiry"),
        CheckConstraint(
            "state IN ('pending','ready','failed','cancelled','expired')",
            name="ck_export_state",
        ),
        CheckConstraint(
            "(state = 'ready' AND payload IS NOT NULL AND generated_at IS NOT NULL) OR "
            "(state <> 'ready' AND payload IS NULL)",
            name="ck_export_content",
        ),
        CheckConstraint(
            "payload IS NULL OR octet_length(payload) <= 524316",
            name="ck_export_payload_size",
        ),
        CheckConstraint(
            "(state = 'failed' AND failure_code IS NOT NULL AND failure_code IN ('too_large','scope_changed')) OR "
            "(state <> 'failed' AND failure_code IS NULL)",
            name="ck_export_failure",
        ),
        Index("ix_export_requester_created", "requester_id", "created_at"),
        Index("ix_export_state_expiry", "state", "expires_at"),
        Index(
            "ix_export_business_requester_created",
            "business_id",
            "requester_id",
            "created_at",
        ),
    )
