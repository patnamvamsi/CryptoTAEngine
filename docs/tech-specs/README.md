# Trading Engine — Detailed Tech Specs

**Status:** SPEC **v0.2** — revised after review of the statistical core; for re-review.
Nothing in this set is implemented.
**Date:** 2026-12-03 (Australia/Sydney)
**Preconditions:** the proposal in `docs/trading-engine-proposal/` is approved; FIRM_RULES
(`F-01`…`F-28` in the knowledge base) is the governing law.
**v0.1 → v0.2:** MC gate tautology fixed (shuffle → MDD, block bootstrap →
wealth/edge), DoF gate replaced by Deflated Sharpe Ratio + PBO over an append-only
trial ledger, benchmark gate vs beta-matched buy-and-hold added, single-big-win gate
added (F-09 #4), sizing reworked to risk-per-trade (F-13 = 1% risk, not notional),
strategies re-parameterized in days with volatility-normalized Kestner trigger, WFA
windows per F-05 presets, slippage "measurement" claim withdrawn, rule citations
reconciled to FIRM_RULES, **all thresholds pre-registered and frozen (00 §6)**.
Full change record: 00 §9.

## What this set is

The proposal answered *what* and *why*. This set answers *exactly how*: module layout,
function signatures, SQL DDL, JSON contracts, thresholds, API request/response bodies,
test plans, and per-phase acceptance criteria. When a spec says "F-07", it cites
FIRM_RULES rule F-07; when it cites a book chapter, the rule's traceability table in
FIRM_RULES shows which book.

## Document map (and how they split later)

| Doc | Covers | Later home |
|---|---|---|
| `00-SHARED-CONTRACTS.md` | Service topology, auth, DB ownership, new-table DDL, verdict JSON schema, cost model, kill-switch contract, config matrix | split: DDL + schema → all repos that touch them; config → each service's own doc |
| `01-CRYPTOTAENGINE.md` | Strategies S1–S4, validation module (gates/WFA/MC/timescale/sizing), cost wiring, API, Celery, tests, phases | `CryptoTAEngine` |
| `02-CRYPTOWeBSERVER.md` | Proxy views, Django models, frontend panels (Gates/WFA/MC/Sizing), kill-switch UI | `CryptoWebServer` |
| `03-CRYPTOMARKETDATA.md` | Data inventory, per-strategy data needs, gaps, backfill plan, regime/benchmark feeds | `CryptoMarketData` |
| `04-CRYPTODECISIONENGINE.md` | Kill-switch contract as consumed by the engine, v1.5 paper/live bridge | `CryptoDecisionEngine` |

Per the current arrangement, all docs live here in `CryptoTAEngine` on branch
`feat/trading-engine`. Splitting later = moving each doc into its repo under
`docs/` with no content changes beyond import paths.

## Conventions used across all specs

- **PASS/FAIL/NA** — gate statuses. `NA` requires a written justification stored in the
  gate record (no silent skips).
- **Hard gate** — a FAIL forces `verdict: rejected`. **Soft gate** — a FAIL forces
  `verdict: needs_review` (human may promote with a logged reason, F-26).
- **No gate override in code.** There is no flag, env var, or API parameter that
  suppresses a gate. The only escape is a human `needs_review` → `approved` transition,
  which writes an audit row (F-26 change log).
- **Multiple testing is corrected, not just logged.** Every evaluated parameter
  combination lands in the append-only `trial_ledger`; the Deflated Sharpe Ratio gate
  consumes the count (F-04/F-09/F-10). "Approved" means "survives the count of things
  we tried on this asset" — not "best of N in one run".
- **Benchmarked, not just profitable.** Every strategy is compared against
  buy-and-hold at matched exposure (beta-matched); a long-beta strategy must show
  positive alpha and IR to pass (01 §4.3).
- **Sizing = risk per trade.** F-13's 1% is the *risk* budget per trade (1% ÷ median
  loss → position), and F-12's half-Kelly is the other ceiling:
  `f = min(1%/L, half-Kelly, 1.0)`. Never a notional cap.
- **Costs are always in** (F-11): every metric in a spec is the *net* metric unless
  explicitly labelled gross. The slippage floor is a **disclosed assumption** in
  backtest; real slippage measurement (F-19) starts with the v1.5 fill loop.
- **Taker-only** (F-18): all fill models assume crossing the spread at the next bar
  open. No maker logic, no queue-position assumptions.
- **Pre-registered thresholds.** All gate thresholds are frozen in 00 §6, dated
  2026-12-03 before the first validation run. Changing one is a change-log event
  with sign-off, not a tweak.
- **IDs**: engine-generated UUIDv4 hex strings (matches `backtest_runs.id` String PK).
- **Money**: floats, currency implied by venue (USDT / INR); no decimal types (parity
  with existing `backtest_runs` columns).

## Reading order

1. `00-SHARED-CONTRACTS.md` — read first; everything else references it.
2. `01-CRYPTOTAENGINE.md` — the core.
3. `02`…`04` — in parallel; each is self-contained once 00 is read.

## Out of scope (explicit)

- Market making / latency work (F-18).
- Options strategies S6 — **data-gated, out of v1** (no chain/IV history yet).
- S5 seasonality — **excluded v1** with explicit revisit criteria (01 §3.7).
- US equity data (no source in v1).
- Live trading (separate go/no-go per the proposal; this spec set ends at *sizing
  proposals* and the *paper bridge contract*).
