# Phase 1 delivery note (ADR-0032)

_Queue item E12 on the Phase 1 work queue (#516). Docs only: no rule, contract
or code changes._

## How the playbook and ADR-0032 fit together

- **The playbook stays the target specification.** Nothing in this note
  removes, weakens or rewrites a playbook requirement, and the full source
  still wins over any summary of it.
- **ADR-0032 governs Phase 1 order and process.** Phase 1 is a personal,
  single-user research platform. Work is taken only from the owner-approved
  queue on #516, in its listed order, evidence before breadth: one strategy
  from validated data to a reproducible verdict before more analysis breadth.
- Where the playbook's delivery sequence (Chat 12) or process differs from the
  queue, the queue and ADR-0032 decide **what is built now**; the playbook
  decides **what "done" means** when a capability is eventually built.
- Everything the playbook requires that is not in the queue is **deferred**,
  not dropped. The deferred list below gives the reason for each. Moving an
  item into Phase 1 is an owner decision on #516.
- The safety rules never relax: live trading disabled, no exchange
  credentials, no LLM-to-exchange path, paper, testnet, live and autonomous
  execution behind their existing approval gates (`AGENTS.md`, Chat 1 §3).

## Queue items mapped to playbook sections

Status is as recorded on #516 when this note was written (2026-12-22). The
queue issue is the live record; this table is not updated per merge.

| Queue item | What it delivers | Playbook section(s) | Status |
|---|---|---|---|
| E1 | Strategy verdict lane (PASS / FAIL / INCONCLUSIVE), per-coin drawdown rule | Chat 6 (evidence qualification), Chat 7 (validation) | Done (#518, #519) |
| E2, E2c2, U2j | Owner trade outcomes (fills, fees, net result) and decision journal against the viewed snapshot | Chat 1 (supervised human decision), Chat 8 (P&L), Chat 10 (audit trail) | Done |
| E2b, E2e2, E2w, E14 | Fail-closed candle checks, refresh window and snapshot read fixes, candle reuse | Chat 4 (data validation, provenance) | Done |
| E2c, E2c3 | Docker-local GET access, daily research check | Chat 2 (API layer), Chat 10 (operations) | Done |
| E2d | Indicator parity and hand-computed backtest golden tests | Chat 5 (calculation correctness), Chat 7 (reproducibility) | Done (#532) |
| E2e, E2f, E2t, E2u | Pre-registered strategies A, B and the C1–C9 tournament with per-trade records | Chat 6 (strategy engine), Chat 7 (holdout, costs, anti-overfitting) | Done; all FAIL except C2 GOLD_PASS on PAXG |
| E2f2, E2f3, E2v | Forward signal tracker, required strategy on markers, C2 forward paper tracking | Chat 6 (signal lifecycle), Chat 7 (forward testing) | Done |
| E3, U5 | Strategy markers API and evidence panel | Chat 6 (signal evidence), Chat 11 (explainable UI) | Done |
| E4, U8 | Owner results scored against cash, buy-and-hold and NO_TRADE baselines | Chat 7 (baselines), Chat 8 (performance) | Done |
| E11 (E11a, E11b), O7 | Futures public data (klines, funding, premium index) and funding-carry study | Chat 4 (derivatives data), Chat 7, Chat 8 (leverage, liquidation, funding) | Done; funding-carry FAIL |
| E8 | Verified backup and restore of journal and outcome records | Chat 10 (recovery) | Code done (#777); owner's first backup pending |
| E9 | Spot operational checkpoint: provider → UI, backup, prospective measurement | Chat 10 (observability, recovery), Chat 12 (milestone checks) | Procedure merged (#779); owner run pending |
| E10 | Operator runbook for the local stack | Chat 10 (operations), Chat 12 | Done (#779) |
| E12 | This note | Chat 12 (roadmap and protocol) | This PR |
| E5, E6, E7, E13 | Indicator breadth (SMA/WMA, SMC, Fibonacci, Wyckoff, OBV, ADX, Ichimoku) and the Spot trade replay pilot | Chat 5, Chat 4 | Retired, not built (owner-answer:retire-e5-e7-e13) |
| Signal engine, order-flow, recorder, practice signals, Telegram, key levels, Fear & Greed (plans on #516) | Deterministic practice signals with levels and track record, order-flow recorder and desk, alerts, sentiment display | Chat 3 Category A (deterministic engines), Chat 4 (market, derivatives, sentiment data), Chat 6, Chat 10 (notifications), Chat 11 | Done per the #516 owner answers; practice signals are labelled not validated |
| Lane R studies (trial ledger) | Pre-registered research studies with sealed tests | Chat 7 | Ongoing per owner approval |
| U1–U8, UI bundles, Order-flow desk | Trading desk shell, charts, drawing tools, Today, Strategy lab, My results | Chat 11 | Done, except items still unchecked on the queue: U9 (partly delivered) and Bundle 3 Futures views (UF1–UF4) |
| O1–O7 | Owner-run studies, rebuilds and journalling | Chat 1 (human supervision), Chat 7 | O2 open; others done |

## Deferred playbook requirements

| Playbook section | Requirement not in the Phase 1 queue | Reason deferred |
|---|---|---|
| Chat 1 §4, Chat 9 | Paper trading, live supervised trading, autonomous modes; human approval gateway for orders; CCXT and exchange execution | Behind existing explicit approval gates; no strategy has passed, so there is nothing to execute. Live trading stays disabled. |
| Chat 2 | Full multi-plane enterprise deployment (separate services, control plane, scaling) | Phase 1 is single-user on the owner's machine; ADR-0032 right-sizes the process. Customer rollout is Phase 2. |
| Chat 3 Categories B and C | AI analyst teams, debate and governance agents producing trade views | Paused breadth (ADR-0032 §1); the deterministic engine is the only signal source. |
| Chat 4 | On-chain, fundamental and macro data; paid depth or alternative data providers | No passed strategy uses them; paid services are an owner decision. |
| Chat 5 | SMC, Wyckoff, Fibonacci, meta-analysis as engine inputs; further indicators | Retired from the queue (E5–E7); descriptive chart drawings only, no proven edge. |
| Chat 6 | 75%+ evidence qualification through the governed ADR-0019 / ADR-0030 path | Lean verdict lane used first (ADR-0032 §2); governed integration when worth its cost. |
| Chat 7 | Walk-forward optimisation and parameter search beyond pre-registered rules | Pre-registration only in Phase 1: no tuning, no extra candidates. |
| Chat 8 | Portfolio-level risk engine, correlation limits, automated position sizing for orders | Needs an execution path and a passed strategy; sizing stays a research preview. |
| Chat 10 | Multi-user security, full observability stack, incident automation | Single user, local stack; operator runbook and backup drill cover Phase 1. |
| Chat 11 | Futures views (UF1–UF4), offline and accessibility checks across the shell (U9) | Still unchecked on the queue; Lane U belongs to the owner's local UI session. |
| Chat 12 | Full roadmap sequence and Copilot protocol as written | ADR-0032 replaces the Phase 1 order and process; the playbook sequence resumes as the reference for Phase 2. |
| Chat 13 | Adaptive learning, self-awareness and experience engines | Gated: learning needs a validated strategy and real outcomes first. |
