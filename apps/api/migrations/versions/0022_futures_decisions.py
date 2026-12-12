"""Allow C-107v3 Futures decisions in the journal request index (#673)."""

from alembic import op

revision = "0022_futures_decisions"
down_revision = "0021_decision_signal_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Additive: widens the allowed C-107 versions; existing rows still match.
    op.drop_constraint(
        "ck_journal_request_scope", "research_journal_requests", type_="check"
    )
    op.create_check_constraint(
        "ck_journal_request_scope",
        "research_journal_requests",
        "profile = 'PERSONAL_SPOT_RESEARCH' AND contract_id = 'C-107' "
        "AND version IN ('1', '2', '3')",
    )


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is prohibited for retained decisions.")
