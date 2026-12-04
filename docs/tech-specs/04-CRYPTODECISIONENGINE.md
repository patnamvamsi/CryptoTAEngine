# 04 — CryptoDecisionEngine (contract + v1.5 bridge spec)

> **v0.4 (2026-12-04):** revised against the book corpus; changes in `00` §9, deviations
> and open decisions in `00` §10. Older version notes below are history.

**v0.3** — sizing handoff aligned to the one-unit chain (01 §4.8: `f = min(f_risk,
half_kelly, f_dd, 1.0)`, all notional/equity) and the F-27 halt line (`kill_line`);
F-19 fill loop added to the v1.5 scope.

Scope: **no v1 code changes.** This document pins the contracts the new engine code
consumes, and specifies the v1.5 paper/live bridge end-to-end.

---

## 1. v1: what the TA Engine consumes (existing, unchanged)

| Contract | Location | Contract |
|---|---|---|
| Kill status read | `GET /oms/kill` (00 §8) | 200 with `oms_risk_state` shape; **503 `kill_unreadable` on unreadable state** |
| Kill write | `POST /oms/kill` | body `{engaged, reason, actor}` — WebServer-only path (02 §3.4) |
| Fail-closed behavior | `app/risk/gate.py::KillUnreadable` | any order submission while kill state unreadable → 503; dispatch code must treat 503 as *abort*, never *retry-through* |
| Risk limits | `shared/schemas.py::RiskLimits` | `max_notional_per_order`, `allowed_symbols`, `allow_live` (default False), `allow_short` (default False), `live_sources` allow-list — these are the hard execution ceilings; the TA Engine's sizing proposal (01 §4.8) must produce qty **within** these limits, not around them |
| Signal intake | `signal_intents` table + `runner_cursors` | intents are appended by the runner; the TA Engine is a **reader** only for replay/diagnostics in v1 |

**Rule (00 §8, restated):** backtests and validation never call the kill switch.
Only intent dispatch does.

## 2. v1.5 paper bridge — end-to-end spec

Trigger: a strategy row in `validation_runs` with `verdict = 'approved'`.

### 2.1 Shared strategy implementation (new file in `shared/`)

`shared/strategies/donchian.py` (first one; one per approved strategy):

```python
class DonchianBreakout:
    name = "donchian"
    def __init__(self):
        self.params = {}; self.warmup = 41   # in daily bars
    def setup(self, params): ...          # defaults per 01 §3.1
    def on_bar(self, bar, state) -> Optional[SignalIntent]:
        # closes = [b.close for b in state.bars]  (bar is already last element)
        # entry: close > max(closes[-entry_len-1:-1])   (current bar excluded from window)
        # exit:  close < min(closes[-exit_len-1:-1])   (Kestner: closes)
        # returns SignalIntent(source="vritti.donchian", side=BUY/SELL,
        #                      as_of=bar.ts, features={...}, stop=None)
    def on_stop(self): ...
```

Constraints (enforced by existing adapters, 01 §3.1):
- `on_bar` must not append to `state.bars` (RuntimeError on violation — existing).
- `warmup` must equal the longest indicator window (entry_len) so no signal fires
  before the window is full.
- `source` id = `vritti.<name>` — this string is the allow-list key (2.3).
- Long-only v1.5: emit BUY intents only; SELL intents = close-position (runner maps
  SELL with open position → reduce-only order; SELL with flat position → dropped +
  logged). This matches `OrderIntent.reduce_only` and the adapter's existing
  `if not self.position: skip sell` behavior.

### 2.2 Sizing handoff

The runner (DE) does not compute sizing. The approved strategy's `SizingProposal`
(01 §4.8) is the *only* sizing source. It carries the **one-unit chain** (every term
is position notional / equity), not a bare number: `{"f": …, "f_risk": …,
"half_kelly": …, "f_dd": …, "binding": …, "qty": …, "notional": …, "kill_line": …,
"basis": "OOS n=…, p=…, W̄=…, L̄=…, L_max=…, mdd_p95=…"}`:

- `f` = min(`f_risk = 1%/L_max`, `half_kelly` (F-12, exact payoff form),
  `f_dd = 25%/mdd_p95` (F-07), 1.0) — all in the same unit (01 §4.4/§4.8).
  In practice F-13's risk budget binds when the edge is real; half-Kelly binds when
  the edge is very weak (and the no-leverage cap of 1.0 binds in between — the report
  always says which, via `binding`). The DE treats `f`/`qty` as a *proposal*, and
  `RiskLimits` caps (2.1) remain the final authority — if `qty > cap`, the order is
  capped, not rejected (log the cap application).
- **`kill_line`** (= `f × mdd_p95`, the F-07 planning drawdown at the proposed size;
  ≤ 25% of equity by construction) is the strategy's **F-27 halt line** — see 2.5.
- Live mode (beyond v1.5 scope, stated for completeness): same caps + exchange
  `stepSize`/lot rounding in the adapter (existing `binance_filters.py` pattern).

### 2.3 Allow-list & enable sequence (process, logged in 00 §9)

1. `verdict = 'approved'` for the strategy+symbol (DB fact).
2. Operator adds `vritti.<name>` to `RiskLimits.live_sources` (DE config) **and** the
   symbol to `allowed_symbols` — both changes are one PR + one 00 §9 change-log row.
3. `ExecutionMode.paper` runs first for ≥ 2 weeks; paper fills are compared against
   the backtest's expected fill model (01 §6) — divergence > 2× slippage floor on the
   median triggers a review, not a silent accept (F-19 feedback loop, 00 §5).
4. Live enablement is a **separate go/no-go** (proposal Phase 4) — nothing in this
   spec authorizes it.

### 2.4 Kill interaction at dispatch

```
dispatch(strategy, bar):
    state = kill_status(venue)          # 01 §9; 503 → abort + log {"event":"dispatch.aborted","reason":"kill_unreadable"}
    if state.kill_engaged and venue in state.kill_venues: abort + log
    else: submit intent
```

No caching of kill state longer than one dispatch cycle (state is cheap to read;
staleness is not).

### 2.5 F-27 halt line (v1.5, new DE component)

Each approved strategy carries `kill_line` (01 §4.8; = `f × mdd_p95`). The v1.5
runner monitors live (paper, then live) MDD per strategy:

```
on bar close (per strategy+symbol):
    mdd_live = current drawdown of the strategy's paper/live equity
    if mdd_live > kill_line:
        engage kill (reason: "F-27 halt: live MDD {mdd:.1%} > kill_line {limit:.1%}",
                       actor: "risk-monitor")      # auto-engage — F-27 suspends pending review
        log {"event": "f27.suspended", "strategy": …, "mdd_live": …, "kill_line": …}
```

- Auto-engage is the rule-compliant behavior ("suspended pending review", F-27);
  **release is human** (02 §3.4 guard: reason + actor).
- This is a new small DE component (a per-strategy MDD monitor feeding the existing
  `oms.set_kill`) — the *only* v1.5 DE code addition. Everything else in this document
  reuses existing endpoints.

### 2.6 F-19 slippage loop (v1.5 — "measured, not assumed")

The v0.1 spec claimed the bar gap was a slippage measurement; v0.2 withdraws that
(00 §7). The real F-19 loop starts here, in v1.5, when fills exist:

1. Every paper (then live) fill is logged with its **intended price** (signal bar
   close) alongside the actual fill price — the existing fill tables gain one column
   or a JSON field: `intended_price`.
2. Weekly aggregation per instrument:
   `realized_slippage_bps = median(|fill_price − intended_price| / intended_price)`
   (robust, not mean).
3. Feedback: if `realized_slippage_bps` exceeds the cost-profile floor for 2
   consecutive weeks, the profile's slippage floor is raised to the realized value
   (config change + 00 §9 change-log row; the TA Engine's cost profiles are the
   single source of truth — the DE never stores its own cost model).
4. Until the loop has data, backtests charge the **disclosed floor** (5 bps) and the
   report labels it an assumption. That honesty is the point of the correction.

## 3. What DE never changes in this program

- OMS core, paper accounting, adapters, runner clock/cursor logic.
- `RiskLimits` defaults (the binance 200 USDT order cap stays — it is the safety net
  above every sizing proposal).
- Alerting (Alertmanager `receiver: none` in the monitoring stack stays; kill engage
  is a UI action, not an alert).

## 4. Acceptance (v1.5)

1. `shared/strategies/donchian.py` passes the TA Engine golden tests (01 §12.1) via
   `BacktraderStrategyAdapter` — identical signal sequence to the backtrader
   implementation (cross-implementation parity is the whole point of the shared
   protocol).
2. With kill engaged, dispatch is blocked and logged; with kill released, the intent
   appears in `signal_intents` (paper).
3. Capping: a sizing proposal 10× the `max_notional_per_order` cap produces a
   cap-clamped paper order, log line present, no exception.
4. SELL-with-flat-position intents are dropped + logged (long-only guard).
5. F-27: a paper MDD exceeding `kill_line` auto-engages the kill with the
   structured reason; release requires a human (reason + actor); a second breach
   after release re-engages.
6. F-19: after 2 weeks of paper fills, the weekly realized-slippage report exists per
   instrument and any profile-floor raise is reflected in the next backtest's charged
   costs (00 §7 feedback path).
