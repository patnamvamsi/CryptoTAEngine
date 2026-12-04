# Trading Engine — Detailed Tech Specs

> **v0.4 (2026-12-04):** revised against the book corpus; changes in `00` §9, deviations
> and open decisions in `00` §10. Older version notes below are history.

**Status:** SPEC **v0.4** (header below describes v0.3 history) — revised after the second review of the statistical core;
for approval. Nothing in this set is implemented.
**Date:** 2026-12-03 (Australia/Sydney)
**Preconditions:** the proposal in `docs/trading-engine-proposal/` is approved; FIRM_RULES
(`F-01`…`F-28` in the knowledge base) is the governing law.
**v0.1 → v0.2:** MC gate tautology fixed (shuffle → MDD, block bootstrap →
wealth/edge), DoF gate replaced by Deflated Sharpe Ratio over an append-only trial
ledger, benchmark gate vs beta-matched buy-and-hold added, single-big-win gate added
(F-09 #4), sizing reworked to risk-per-trade, strategies re-parameterized in days with
volatility-normalized Kestner trigger, WFA windows per F-05 presets, slippage
"measurement" claim withdrawn, rule citations reconciled to FIRM_RULES, **all
thresholds pre-registered and frozen (00 §6)**.
**v0.2 → v0.3 (second review — the statistical core, corrected):**
1. **DSR formula fixed** — per-period (per-bar) Sharpes throughout;
   `S₀ = √Var(trial Sharpes) × ((1−γ)Φ⁻¹(1−1/N) + γΦ⁻¹(1−1/(N·e)))`, γ = 0.5772;
   N = 1 → S₀ = 0. (v0.2's O(1) constant made S₀ orders of magnitude too large →
   DSR ≈ 0 → the gate would have rejected *everything*.)
2. **Trial Sharpes measured on the gate series** (the one stitched-OOS candidate
   run) via cached backtrader runs — no second implementation.
3. **PBO deferred to NA in v1** (v0.2's definition was not Bailey et al. 2015's;
   DSR already consumes the snooping count).
4. **Ledger deduplicated** (UNIQUE strategy+symbol+tf+params_hash, `ON CONFLICT DO
   NOTHING`) and **every `POST /backtest/run` writes manual rows**.
5. **One gate series for every gate**: WFA = selection on IS windows only →
   candidate = median-of-best → one run on the stitched OOS series → benchmark, MC,
   regime, costs, sizing, DSR all evaluate that one run.
6. **Benchmark: `t_alpha ≥ 2.0`** (v0.2's IR-0.2 floor ≈ t 0.5 was not a
   significance test); IR/alpha reported as context.
7. **MC: `pnl_p05 > 0` is the sole gate**; the MDD clause moved to sizing as
   `f_dd = 25%/mdd_p95` (it passed by construction before); block length in **bars**.
8. **Sizing in one unit (notional/equity)**: `f = min(1%/L_max, half-kelly-exact,
   f_dd, 1.0)`; `L_max` = worst OOS loss; worked example recomputed (risk budget
   binds at 21.7% notional; p95 loss ≈ 1.0% of equity; kill line ≈ 6%).
9. **Regime: absent regime → NA with reason** (not FAIL); SMA split is 200-*days*.
10. **WFA: grid ≤ 25 combos + timing preflight probe** (truncate to 2 windows with
    `wfa_truncated` flag, or fail preflight — no silent shrinkage).
11. **Biases gate honestly labelled** (survivorship clause = disclosure, not a test).
Full change record: 00 §9.

**v0.3 → v0.4:** look-ahead leak in the stitched OOS series removed; degrees-of-freedom
gate restored (Pardo's definition); Kestner rules restored to the book; WFE per Pardo;
attribution corrected (the evaluation-and-optimization book is **Robert Pardo's**);
F-06/F-08 reject as written. Where the v0.3 list above differs, v0.4 wins.

**v0.4 decision:** the benchmark t-test is a soft gate (00 §10).

## Building it: use `implementation/`

[`implementation/00-INDEX.md`](implementation/00-INDEX.md) holds the numbered build
specs (files 01–20: tasks, signatures, algorithms, acceptance tests). A coding agent
implements those in order. Where they differ from `00`–`05` below, **they win**; the
differences and the decisions still needing sign-off are listed in its §5.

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
| `05-STRATEGY-CATALOGUE.md` | Every strategy found in the digests and book texts: coverage table, rules, evidence, gaps (reference; v1 scope unchanged) | `CryptoTAEngine` |

Per the current arrangement, all docs live here in `CryptoTAEngine` on branch
`feat/trading-engine`. Splitting later = moving each doc into its repo under
`docs/` with no content changes beyond import paths.

## Conventions used across all specs

- **PASS/FAIL/NA** — gate statuses. `NA` requires a written justification stored in the
  gate record (no silent skips).
- **Hard gate** — a FAIL forces `verdict: rejected`. **Soft gate** — a FAIL forces
  `verdict: needs_review` (human may promote with a logged reason, F-26).
- **Configurable through profiles** (00 §11); only `baseline` or official profiles can
  approve.
- **No gate override in code.** There is no flag, env var, or API parameter that
  suppresses a gate. The only escape is a human `needs_review` → `approved` transition,
  which writes an audit row (F-26 change log).
- **Multiple testing is corrected, not just logged.** Every *distinct* evaluated
  parameter combination lands in the deduplicated `trial_ledger` (one row per
  strategy+symbol+tf+params, ever — re-runs are idempotent), including manual
  `POST /backtest/run` combinations; the Deflated Sharpe Ratio gate consumes the
  count (F-04/F-09/F-10). "Approved" means "survives the count of things we tried on
  this asset" — not "best of N in one run".
- **Benchmarked, not just profitable.** Every strategy is compared against
  buy-and-hold at matched exposure (beta-matched); a long-beta strategy must show
  positive alpha to pass; `t_alpha ≥ 2.0` is a soft gate (01 §4.3);
  IR and alpha magnitude are reported as context.
- **Sizing in one unit (notional/equity).** F-13's 1% is a *risk* budget per trade
  (→ `f_risk = 1%/L_max`, L_max = worst OOS loss); F-12's half-Kelly (exact payoff
  form) and F-07's planning drawdown (`f_dd = 25%/mdd_p95`) are ceilings in the same
  unit: `f = min(f_risk, half_kelly, f_dd, 1.0)`, cap 1.0 = no leverage in v1 (01
  §4.8). The report names which ceiling binds.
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
