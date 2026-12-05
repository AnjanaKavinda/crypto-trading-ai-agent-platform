"""Allow the EX1 research Spot symbols in market payloads and snapshots (#606).

Additive: both allowlists only gain the research instruments; every existing
row still matches. The list is spelled out so this migration never changes
when the registry later grows.
"""

from alembic import op

revision = "0017_research_symbols"
down_revision = "0016_signal_records"
branch_labels = None
depends_on = None

_INSTRUMENTS = (
    "'BTC-USDT-SPOT','ETH-USDT-SPOT','BNB-USDT-SPOT','SOL-USDT-SPOT',"
    "'XRP-USDT-SPOT','ADA-USDT-SPOT','DOGE-USDT-SPOT','LTC-USDT-SPOT',"
    "'LINK-USDT-SPOT','AVAX-USDT-SPOT','DOT-USDT-SPOT','TRX-USDT-SPOT',"
    "'BCH-USDT-SPOT','PAXG-USDT-SPOT'"
)


def upgrade() -> None:
    op.drop_constraint(
        "ck_market_payload_scope", "lineage_market_payloads", type_="check"
    )
    op.create_check_constraint(
        "ck_market_payload_scope",
        "lineage_market_payloads",
        "contract_id = 'C-001' AND document::jsonb #>> '{payload,observation_type}' "
        "= 'OHLCV' AND document::jsonb #>> '{payload,venue_id}' = 'BINANCE-SPOT' "
        f"AND document::jsonb #>> '{{payload,instrument_id}}' IN ({_INSTRUMENTS})",
    )
    op.drop_constraint(
        "ck_spot_research_instrument", "spot_research_snapshots", type_="check"
    )
    op.create_check_constraint(
        "ck_spot_research_instrument",
        "spot_research_snapshots",
        f"instrument_id IN ({_INSTRUMENTS})",
    )


def downgrade() -> None:
    raise RuntimeError("Destructive downgrade is prohibited for retained data.")
