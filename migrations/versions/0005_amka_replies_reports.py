"""Secure reply delivery metadata and immutable explicit report periods."""

import sqlalchemy as sa
from alembic import op

revision = "0005_amka_replies_reports"
down_revision = "0004_amka_capture"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("amka_capture_outcomes", sa.Column("report_start", sa.Date()))
    op.add_column("amka_capture_outcomes", sa.Column("report_end", sa.Date()))
    op.create_check_constraint(
        "ck_capture_report_period",
        "amka_capture_outcomes",
        "(outcome = 'summary_requested' AND report_start IS NOT NULL AND report_end IS NOT NULL AND report_end > report_start AND report_end - report_start <= 31) OR "
        "(outcome <> 'summary_requested' AND report_start IS NULL AND report_end IS NULL)",
    )
    op.create_table(
        "amka_outbound_replies",
        sa.Column("outbox_id", sa.Uuid(), primary_key=True),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider_sid", sa.String(34), unique=True),
        sa.Column("reason", sa.String(40)),
        sa.ForeignKeyConstraint(["outbox_id"], ["amka_outbox_events.id"]),
        sa.CheckConstraint(
            "state IN ('working','retry_wait','accepted','delivered','read','failed','suppressed','uncertain')",
            name="ck_outbound_reply_state",
        ),
        sa.CheckConstraint(
            "state NOT IN ('accepted','delivered','read') OR provider_sid IS NOT NULL",
            name="ck_outbound_reply_sid",
        ),
    )
    op.create_index(
        "ix_outbound_reply_check", "amka_outbound_replies", ["state", "checked_at"]
    )


def downgrade():
    # Disposable empty database only; dropping delivery evidence is unsafe in production.
    op.drop_table("amka_outbound_replies")
    op.drop_constraint(
        "ck_capture_report_period", "amka_capture_outcomes", type_="check"
    )
    op.drop_column("amka_capture_outcomes", "report_end")
    op.drop_column("amka_capture_outcomes", "report_start")
