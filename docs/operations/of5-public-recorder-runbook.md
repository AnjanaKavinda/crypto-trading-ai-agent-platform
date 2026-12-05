# OF5 public-data recorder: deployment runbook

Issue #603 · plan `claude-correction:live-view-and-recorder-plan` on #516 ·
owner answer: run it on "a small cloud server".

The recorder runs 24/7 and records **Binance public market streams** for
BTCUSDT and ETHUSDT on Spot and USDⓈ-M. It has **no API keys, no account and no
order path**. What it records:

- aggregate trades
- order-book diff updates, sequence-checked against REST depth snapshots
- mark price and funding
- forced orders (liquidations)

Recorded data is **not evidence** until a later validation step (OF3/OF4)
accepts it.

**Only you can do the steps marked _OWNER_:** choosing a provider, creating
and paying for the server, and holding its login. Claude never receives the
server's address, passwords, SSH keys or provider credentials.

## What you get on disk (`/data` in the container)

| Path | Content |
| --- | --- |
| `data/<market>/<day>/<market>-<YYYYMMDDTHH>-<n>.jsonl.gz` | One gzip JSON-lines file per market per UTC hour. Each line is `{"recv_ms", "conn", "msg"}`, and `msg` is the exchange message unchanged. `n` counts restart segments within the hour. |
| `manifests/<day>.jsonl` | One line per **closed** file: SHA-256, bytes, record count, first/last receive time. A data file with no manifest line (crash before close) is not trusted. |
| `gaps.jsonl` | Every `DISCONNECTED`, `SEQUENCE_GAP`, `SNAPSHOT_NOT_BRIDGED` and `SNAPSHOT_FAILED`. Gaps are recorded, never filled or patched. |
| `health.json` | Heartbeat, rewritten every 10 s. Shows connection states, last message times, message counts, book states (`LIVE` / `SYNCING` / `AWAITING_SNAPSHOT`) and recent gaps. |

**Order-book rules (from Binance's documented sync procedure):**
- Every disconnect or sequence break is a gap, followed by a fresh REST snapshot and a re-sync.
- Each hour also records one REST snapshot per book. That lets every hourly file be rebuilt on its own.
- Binance closes every stream connection after about 24 hours. Each of those reconnects appears as a short `DISCONNECTED` gap. That is expected, and it is recorded honestly.

## 1. Provision (_OWNER_)

1. Pick a provider and a region **where access to Binance public market data is permitted**. Use the same terms and region review you used for Spot collection.
2. **Size for the first-day measurement:** start with the smallest general-purpose VM that has 1 vCPU, 1–2 GB RAM, 30 GB disk and Ubuntu 24.04 LTS. Do not pick a long-term size or retention yet (see step 5).
3. **Security:**
   - Log in with an SSH key only.
   - Open **no inbound ports** except SSH, ideally only from your own IP.
   - The recorder needs outbound HTTPS/WSS only.
   - Put no exchange keys and no other secrets on the server.

## 2. Install

On the server:

```bash
sudo apt-get update && sudo apt-get install -y docker.io git
sudo usermod -aG docker "$USER"   # log out and back in once
git clone https://github.com/AnjanaKavinda/crypto-trading-ai-agent-platform.git
cd crypto-trading-ai-agent-platform
git checkout dev                   # or the merged commit you approved
docker build -f apps/api/Dockerfile.recorder -t public-recorder .
sudo mkdir -p /srv/recorder && sudo chown 10001 /srv/recorder
```

## 3. Start

```bash
docker run -d --name public-recorder --restart unless-stopped \
  -v /srv/recorder:/data public-recorder
```

To stop it cleanly, run `docker stop public-recorder`. It closes the current files and writes their manifest lines.

## 4. Verify (first 10 minutes)

```bash
docker ps --filter name=public-recorder        # STATUS shows (healthy) after ~1 min
cat /srv/recorder/health.json                   # see the checklist below
ls -R /srv/recorder/data | head
tail -n 5 /srv/recorder/gaps.jsonl              # only the start-up entries expected
```

In `health.json`, check that:
- all three connections are `CONNECTED`;
- all four books are `LIVE`;
- `last_message_at` is within the last few seconds.

**If USDⓈ-M stays disconnected:** Binance serves USDⓈ-M trades, mark price and forced orders on `/market` and the book on `/public`. The URLs are in `apps/api/src/trading_platform_api/recorder/runner.py`. Report the error on #603; don't edit the server.

After the first full UTC hour, `manifests/<today>.jsonl` has one line per market.

## 5. Measure storage (after the first full UTC day), then decide retention

```bash
docker exec public-recorder python -m trading_platform_api.recorder \
  summary --out /data --day 2026-12-06        # the first complete UTC day
du -sh /srv/recorder
```

Post the `summary` JSON (bytes per market, files, records, gaps) on #603. Claude then posts the storage estimate and the retention and size options. **No retention setting is fixed before that measurement.** Until then, nothing is deleted automatically, so watch free disk space (`df -h /`).

## 6. Update

```bash
cd crypto-trading-ai-agent-platform && git pull
docker build -f apps/api/Dockerfile.recorder -t public-recorder .
docker stop public-recorder && docker rm public-recorder
docker run -d --name public-recorder --restart unless-stopped \
  -v /srv/recorder:/data public-recorder
```

The stop and start appear in `gaps.jsonl` as a disconnect, and the next file is a new segment. Existing files are never rewritten.

## 7. Backups and access

Copy closed files off the server with `rsync`/`scp` from your own machine, using your SSH key. Check copies against `manifests/*.jsonl` (`sha256sum`). Never copy a file that has no manifest line yet.
