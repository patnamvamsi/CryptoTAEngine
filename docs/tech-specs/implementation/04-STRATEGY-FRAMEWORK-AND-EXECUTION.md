# 04 — Strategy framework and execution

**Goal:** the contract every new strategy implements, the fill model, costs, one
reference simulator and one backtrader executor that must agree.

## 1. Signal model contract — `app/strategies/signals/base.py`

```python
@dataclass(frozen=True)
class Position:                    # as known at decision time
    side: int                      # 0 flat, +1 long, -1 short (from file 13)
    entry_index: int | None        # index of the bar whose OPEN filled the entry
    entry_price: float | None      # fill price including slippage

@dataclass(frozen=True)
class Decision:
    target: int                    # desired side after next bar's open
    note: str = ""                 # e.g. "entry:breakout", "exit:time"

class SignalModel(ABC):
    id: str
    def __init__(self, params: dict, exchange: str, timeframe: str)   # validates, merges defaults
    params: dict                   # canonical: every parameter present
    def warmup_days(self) -> int
    def prepare(self, bars: pd.DataFrame) -> Mapping[str, np.ndarray]   # causal
    def new_state(self) -> dict
    def decide(self, i: int, ind: Mapping, pos: Position, state: dict) -> Decision
```

Rules:
- `decide(i)` reads `ind[*][≤ i]`, `pos` and `state` only.
- Missing indicator (NaN) → return `Decision(pos.side)` (no change).
- `state` holds only values derived from bars `≤ i` and fills already made.
- `decide` is called for **every** bar from 0 in order, so recursive state (phases,
  last pivots) warms up; entries are suppressed outside the trading window by the
  engine, not by the model.
- A model never both exits and enters on one bar: from long it may return 0 or 1.
- Invalid or unknown parameter → `ValueError`.
- Models never size positions.

## 2. Trading window

`trade_start` (inclusive) and `end_exclusive` bound a run. Bars before `trade_start`
are warm-up. With `n` bars whose last index is `n-1`, and `s` the first index with
`ts ≥ trade_start`:

- an entry or exit decided at `i` fills at the open of `i+1`;
- if `i + 1 < s`, the target is forced to 0;
- at `i ≥ n-2` the target is forced to 0 (any open position exits at the open of the
  last bar; no entry can happen there) — DEC-05;
- the engine still calls `decide` and then overrides.

## 3. Costs — `app/execution_sim/costs.py`

```python
@dataclass(frozen=True)
class CostProfile: key: str; commission_bps: float; slippage_bps: float
def resolve_cost_profile(exchange, instrument_class="spot", overrides: dict | None=None)
```

| key | commission per side | slippage per fill |
|---|---|---|
| `binance:spot` | 10 | 5 |
| `zerodha:delivery` | 0 | 5 |
| `zerodha:intraday` | 20 | 10 |
| `zerodha:fno` | 30 | 10 |

Values come from the active validation profile when one is given (06). Negative values
→ `ValueError`. Zero costs are allowed only in unit tests via `overrides`.

## 4. Fill and sizing model

- Market order at the next bar's open. Buy fill = `open*(1+s)`, sell = `open*(1-s)`,
  `s = slippage_bps/1e4`. The slipped price may fall outside the bar's range.
- Commission = `c * qty * fill`.
- Research sizing: `f = 1.0` of current cash: `qty = cash / (fill*(1+c)) * (1 - 1e-9)`.
  Fractional quantity (NSE: floor to whole shares, skip if 0).
- One position at a time, no pyramiding (until file 13).

**Backtrader configuration (verified 2026-12-04, DEC-02):**

```python
cerebro = bt.Cerebro(cheat_on_open=True, stdstats=False)
cerebro.broker.setcash(initial)
cerebro.broker.setcommission(commission=c)
cerebro.broker.set_slippage_perc(perc=s, slip_open=True, slip_limit=True,
                                 slip_match=True, slip_out=True)
```

Executor (`app/execution_sim/bt_executor.py`):

```python
class SignalModelExecutor(bt.Strategy):
    params = (("model",None), ("ind",None), ("trade_start_idx",0),
              ("cost",None), ("n_bars",0))
    def next(self):       # i = len(self.data)-1 ; call model.decide, apply §2 overrides,
                          # store self.pending = target
    def next_open(self):  # execute self.pending against self.position:
                          # 0->1: self.buy(size=qty computed from self.data.open[0])
                          # 1->0: self.close()
    def notify_order(self, order):  # record fills; any Margin/Rejected/Cancelled -> raise
```

`ind` is `model.prepare(bars)` computed once before the run. A rejected order is a bug:
raise `BacktestError`.

## 5. Reference simulator — `app/execution_sim/simulate.py`

A plain Python loop implementing §2–4 without backtrader:

```python
def simulate(model, bars, *, trade_start=None, initial=10_000.0, cost,
             lot_integer=False) -> RunResult
```

Per bar `i`: (1) if a pending target differs from the position, fill at `open[i]`;
(2) mark equity = `cash + qty*close[i]`; (3) call `decide(i)` with the position as it
now stands; apply overrides; store pending.

`run_model(model, bars, …, engine="backtrader"|"reference")` is the public entry point.
**Reported runs use backtrader.** The reference simulator exists for tests and parity.

## 6. Results — `app/execution_sim/records.py`

```python
@dataclass(frozen=True)
class Trade:
    entry_ts: datetime; exit_ts: datetime; side: int; qty: float
    entry_ref: float; exit_ref: float        # bar opens
    entry_fill: float; exit_fill: float
    notional: float                          # qty*entry_fill
    gross_pnl: float                         # side*qty*(exit_ref-entry_ref)
    slippage_cost: float                     # qty*(|entry_fill-entry_ref| + |exit_fill-exit_ref|)
    commission: float
    net_pnl: float                           # gross - slippage - commission
    ret: float                               # net_pnl/notional
    gross_ret: float; cost_ret: float        # gross_pnl/notional ; (slippage+commission)/notional
    bars_held: int                           # exit index - entry index

@dataclass
class RunResult:
    equity: pd.Series        # per bar, from trade_start
    daily: pd.Series         # daily returns from trade_start
    trades: list[Trade]
    in_market_bars: int; total_bars: int
    initial: float; final: float
    params: dict; cost: CostProfile
```

`to_legacy(result)` maps to the existing `/backtest` response shape (`trades` keys of
`base.py::notify_trade`, `equity_curve` list of `{ts,value}`, `metrics` from the
existing `PerformanceMetrics.calculate_all` on **daily** equity).

## 7. Acceptance tests

Fixture model `Scripted(targets)` returns `targets[i]`.

| ID | Test | Expected |
|---|---|---|
| AT-04.1 | opens `[100,100,110,120,120,120]`, closes `[100,105,115,120,120,120]`, daily; scripted targets `[1,1,0,0,0,0]`; commission 10 bps, slippage 5 bps; initial 10000 | one trade: entry bar 1 at **100.05**, exit bar 3 at **119.94**, qty **99.8501747128** (±1e-6), net_pnl **1964.0539** (±1e-3), final equity **11964.0539** |
| AT-04.2 | same through `engine="backtrader"` | identical to AT-04.1 (±1e-6) |
| AT-04.3 | bar whose open equals its low on exit (flat bars) | order still fills at `open*(1-s)` |
| AT-04.4 | entry bar gaps up 20% over the prior close | entry fills; no margin rejection |
| AT-04.5 | target 1 at every bar, `n=10` | entry at open of bar 1, exit at open of bar 9, one trade |
| AT-04.6 | `trade_start` = bar 5, target 1 always | first entry at open of bar 5; equity series starts at bar 5 |
| AT-04.7 | trade identity on any run | `net = gross - slippage - commission`; `final - initial = Σ net` (±1e-6) |
| AT-04.8 | parity: a random scripted target list on `gbm_bars(2000, seed=s)`, s=0..19 | trade timestamps equal; final equity equal within 1e-6 relative |
| AT-04.9 | `resolve_cost_profile("binance")` | 10 / 5 bps |
| AT-04.10 | zero costs, one round trip | net = gross |
