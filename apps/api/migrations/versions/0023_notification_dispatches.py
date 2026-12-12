"""Append-only Telegram notification dispatch record (#690)."""

import sqlalchemy as sa
from alembic import op

revision = "0023_notification_dispatches"
down_revision = "0022_futures_decisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_dispatches",
        sa.Column("message_key", sa.String(160), primary_key=True),
        sa.Column("event", sa.String(16), primary_key=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("detail", sa.String(64), nullable=True),
        sa.CheckConstraint(
            "event IN ('CLAIMED', 'SENT', 'FAILED', 'REPEAT_CLAIMED', "
            "'REPEAT_SENT', 'REPEAT_FAILED', 'ABANDONED')",
            name="ck_notification_dispatch_event",
        ),
    )


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is prohibited for retained records.")
