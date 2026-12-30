"""Bounded private report exports; never store plaintext output."""

import sqlalchemy as sa
from alembic import op

revision = "0006_amka_exports"
down_revision = "0005_amka_replies_reports"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "amka_report_exports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "business_id",
            sa.Uuid(),
            sa.ForeignKey("amka_businesses.id"),
            nullable=False,
        ),
        sa.Column(
            "requester_id", sa.Uuid(), sa.ForeignKey("amka_users.id"), nullable=False
        ),
        sa.Column("request_key", sa.Uuid(), nullable=False),
        sa.Column("membership_generation", sa.Uuid(), nullable=False),
        sa.Column(
            "notice_id",
            sa.Uuid(),
            sa.ForeignKey("amka_consent_records.id"),
            nullable=False,
        ),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("generated_at", sa.DateTime(timezone=True)),
        sa.Column("payload", sa.LargeBinary()),
        sa.Column("failure_code", sa.String(24)),
        sa.UniqueConstraint(
            "business_id", "requester_id", "request_key", name="uq_export_request"
        ),
        sa.CheckConstraint(
            "period_end > period_start AND period_end - period_start <= 366",
            name="ck_export_period",
        ),
        sa.CheckConstraint("expires_at > created_at", name="ck_export_expiry"),
        sa.CheckConstraint(
            "state IN ('pending','ready','failed','cancelled','expired')",
            name="ck_export_state",
        ),
        sa.CheckConstraint(
            "(state = 'ready' AND payload IS NOT NULL AND generated_at IS NOT NULL) OR "
            "(state <> 'ready' AND payload IS NULL)",
            name="ck_export_content",
        ),
        sa.CheckConstraint(
            "payload IS NULL OR octet_length(payload) <= 524316",
            name="ck_export_payload_size",
        ),
        sa.CheckConstraint(
            "(state = 'failed' AND failure_code IS NOT NULL AND failure_code IN ('too_large','scope_changed')) OR "
            "(state <> 'failed' AND failure_code IS NULL)",
            name="ck_export_failure",
        ),
    )
    op.create_index(
        "ix_export_requester_created",
        "amka_report_exports",
        ["requester_id", "created_at"],
    )
    op.create_index(
        "ix_export_state_expiry", "amka_report_exports", ["state", "expires_at"]
    )
    op.create_index(
        "ix_export_business_requester_created",
        "amka_report_exports",
        ["business_id", "requester_id", "created_at"],
    )


def downgrade():
    # Disposable DB only. Do not drop export evidence or data on a persistent environment.
    op.drop_table("amka_report_exports")
