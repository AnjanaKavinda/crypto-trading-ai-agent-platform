"""Practice signals v1: three new append-only tables (#516). Nothing else changes."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0024_practice_signals"
down_revision = "0023_notification_dispatches"
branch_labels = None
depends_on = None

_TABLES = (
    "practice_signals",
    "practice_signal_events",
    "practice_signal_decisions",
)


def _moment(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False)


def upgrade() -> None:
    op.create_table(
        "practice_signals",
        sa.Column("signal_id", sa.String(36), primary_key=True),
        sa.Column("rules_version", sa.String(64), nullable=False),
        sa.Column("setup", sa.String(8), nullable=False),
        sa.Column("coin", sa.String(20), nullable=False),
        sa.Column("timeframe", sa.String(8), nullable=False),
        sa.Column("side", sa.String(8), nullable=False),
        _moment("candle_close_time"),
        _moment("created_at"),
        sa.Column("stars", sa.Integer(), nullable=False),
        sa.Column("document", JSONB(), nullable=False),
        sa.Column("document_sha256", sa.String(64), nullable=False),
        sa.CheckConstraint("setup IN ('S1', 'S2', 'S3')", name="ck_practice_setup"),
        sa.CheckConstraint("side IN ('LONG', 'SHORT')", name="ck_practice_side"),
        sa.CheckConstraint("stars BETWEEN 1 AND 5", name="ck_practice_stars"),
        sa.CheckConstraint(
            "created_at >= candle_close_time", name="ck_practice_created"
        ),
        sa.CheckConstraint(
            "document_sha256 ~ '^[0-9a-f]{64}$'", name="ck_practice_digest"
        ),
    )
    op.create_index(
        "ix_practice_signals_close", "practice_signals", ["candle_close_time"]
    )
    op.create_table(
        "practice_signal_events",
        sa.Column(
            "signal_id",
            sa.String(36),
            sa.ForeignKey("practice_signals.signal_id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("state", sa.String(16), primary_key=True),
        _moment("occurred_at"),
        _moment("recorded_at"),
        sa.Column("detail", JSONB(), nullable=False),
        sa.CheckConstraint(
            "state IN ('TRIGGERED', 'CANCELLED', 'CLOSED')", name="ck_practice_state"
        ),
    )
    op.create_table(
        "practice_signal_decisions",
        sa.Column("decision_id", sa.String(36), primary_key=True),
        sa.Column(
            "signal_id",
            sa.String(36),
            sa.ForeignKey("practice_signals.signal_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("choice", sa.String(16), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        _moment("decided_at"),
        sa.CheckConstraint(
            "choice IN ('FOLLOW', 'PAPER_ONLY', 'SKIP')", name="ck_practice_choice"
        ),
        sa.CheckConstraint(
            "state IN ('ACTIVE', 'TRIGGERED')", name="ck_practice_decision_state"
        ),
        sa.CheckConstraint("length(reason) <= 2000", name="ck_practice_reason"),
    )
    op.create_index(
        "ix_practice_decisions_signal", "practice_signal_decisions", ["signal_id"]
    )
    for table in _TABLES:  # append-only, like the other records
        op.execute(
            f"CREATE TRIGGER {table}_immutable BEFORE UPDATE OR DELETE OR TRUNCATE "
            f"ON {table} FOR EACH STATEMENT "
            "EXECUTE FUNCTION reject_lineage_mutation()"
        )


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is prohibited for retained records.")
