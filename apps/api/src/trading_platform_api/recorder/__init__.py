"""24/7 Binance public-data recorder (OF5, #603).

Records public market streams for BTCUSDT and ETHUSDT on Binance Spot and
USDⓈ-M: aggregate trades, order-book diff updates (sequence-checked against
REST depth snapshots), mark price / funding and forced orders. Output is
hourly gzip JSON-lines files with SHA-256 manifests, a health/heartbeat file
and a gap report. A sequence break or a disconnect is recorded as a gap and
the book is re-synced from a new snapshot; nothing is ever patched or filled.

Public endpoints only: no API keys, no account, no orders. Recorded data is
not evidence until a later validation step (OF3/OF4) accepts it.
"""
