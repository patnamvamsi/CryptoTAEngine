# Trading Engine — Detailed Tech Specs

**Status:** SPEC v0.1 — for review. Nothing in this set is implemented.
**Date:** 2026-12-03 (Australia/Sydney)
**Preconditions:** the proposal in `docs/trading-engine-proposal/` is approved; FIRM_RULES
(`F-01`…`F-28` in the knowledge base) is the governing law.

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
- **Costs are always in** (F-11): every metric in a spec is the *net* metric unless
  explicitly labelled gross.
- **Taker-only** (F-18): all fill models assume crossing the spread at the next bar
  open. No maker logic, no queue-position assumptions.
- **IDs**: engine-generated UUIDv4 hex strings (matches `backtest_runs.id` String PK).
- **Money**: floats, currency implied by venue (USDT / INR); no decimal types (parity
  with existing `backtest_runs` columns).

## Reading order

1. `00-SHARED-CONTRACTS.md` — read first; everything else references it.
2. `01-CRYPTOTAENGINE.md` — the core.
3. `02`…`04` — in parallel; each is self-contained once 00 is read.

## Out of scope (explicit)

- Market making / latency work (F-18).
- Options strategies S6 (data-gated; no chain/IV history yet).
- US equity data (no source in v1).
- Live trading (separate go/no-go per the proposal; this spec set ends at *sizing
  proposals* and the *paper bridge contract*).
