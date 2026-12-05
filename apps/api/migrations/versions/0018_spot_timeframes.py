"""Allow the TF1 part 1 Spot candle intervals in the research read model (#605)."""

from alembic import op

revision = "0018_spot_timeframes"
down_revision = "0017_research_symbols"
branch_labels = None
depends_on = None

_TIMEFRAMES = "'1m','3m','5m','15m','30m','1h','2h','4h','6h','8h','12h','1d'"


def upgrade() -> None:
    # Additive: widens the timeframe allowlist; existing rows still match.
    op.drop_constraint(
        "ck_spot_research_timeframe", "spot_research_snapshots", type_="check"
    )
    op.create_check_constraint(
        "ck_spot_research_timeframe",
        "spot_research_snapshots",
        f"timeframe IN ({_TIMEFRAMES})",
    )


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is prohibited for retained snapshots.")
