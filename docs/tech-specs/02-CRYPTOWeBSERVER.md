# 02 — CryptoWebServer (UI + proxy API spec)

**v0.2** — panel set updated to the v0.2 report (benchmark, multiple-testing, dual
Monte-Carlo distributions, risk-chain sizing, F-27 halt lines).

Scope: Django proxy views, one new model, React panels. **No business logic here** —
all rules live in the TA Engine (docs 00/01). WebServer's job: carry requests, carry
responses, render verdicts, and guard human actions.

---

## 1. New API views (`home/views.py`)

Follow the existing proxy pattern (service headers, TA error translation):

| View | HTTP | Path | Proxies to TA Engine |
|---|---|---|---|
| `ValidationRunAPIView` | POST | `/api/validation/run` | `POST /validation/run` |
| `ValidationStatusAPIView` | GET | `/api/validation/<id>/status` | `GET /validation/{id}/status` |
| `ValidationReportAPIView` | GET | `/api/validation/<id>` | `GET /validation/{id}` |
| `ValidationHistoryAPIView` | GET | `/api/validation/history` | `GET /validation?strategy=&symbol=&limit=` |
| `ValidationApproveAPIView` | POST | `/api/validation/<id>/approve` | `POST /validation/{id}/approve` |
| `CostProfileAPIView` | GET | `/api/costs/profile` | `GET /costs/profile` |
| `KillStatusAPIView` | GET | `/api/oms/kill` | **DE** `GET /oms/kill` (existing proxy pattern to 8003) |

`ValidationApproveAPIView` enforces at the UI edge: `actor` = current Django user's
username (not client-supplied), `reason` required and ≥ 10 chars (F-26 audit); otherwise
422 before the request leaves WebServer.

All views: session auth (existing `apiFetch` cookie flow), no anonymous writes
(anti-feature list, proposal 04).

## 2. Model + serializer (`home/models.py`, `home/serializers.py`)

```python
class ValidationJob(models.Model):
    id = models.CharField(max_length=64, primary_key=True)   # engine validation_id
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    strategy = models.CharField(max_length=64)
    symbol = models.CharField(max_length=32)
    exchange = models.CharField(max_length=16)
    kind = models.CharField(max_length=16)
    status = models.CharField(max_length=16, default='queued')
    verdict = models.CharField(max_length=16, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

Purpose: the user's *queue of validations* (survives browser refresh, feeds the
history tab). Engine remains source of truth for results; this table only tracks
"who asked when" — same pattern as `BacktestJob`.

Serializer change: `BacktestSubmitSerializer.strategy` — replace the static
`ChoiceField` with `CharField(max_length=64)` validated against the live
`GET /strategies` list (cached 60 s) at view time. Keeps the UI from breaking when
strategies are added (anti-feature: no duplicated allow-lists in two places).

## 3. Frontend (`frontend/`)

### 3.1 `api.js`

Add paths: `validation/run`, `validation/{id}/status`, `validation/{id}`,
`validation/history`, `validation/{id}/approve`, `costs/profile`, `oms/kill` (GET).
No new fetch wrapper — existing `apiFetch` suffices.

### 3.2 Components (new files)

| Component | Renders | Data source |
|---|---|---|
| `GatesPanel.js` | overall VERDICT banner (approved = green / needs_review = amber / rejected = red) + one card per gate: rule id (F-xx), name, status chip, metric vs threshold, detail line, book ref | `validation/{id}` → `gates[]` |
| `WalkForwardPanel.js` | table: window #, IS start/end, IS sharpe, OOS sharpe, OOS PF, OOS trades, best params; footer row: WFE vs floor 0.5 (pre-registered), OOS trades vs floor, `variants_tested` (snooping ledger); header shows the F-05 preset (intraday 1y IS/3m OOS, daily 2y/6m) | `wfa` |
| `BenchmarkPanel.js` | B&H stats (return, MDD, Sharpe, costs in), beta, **alpha_ann vs beta-matched B&H**, IR, sample disclosure (bars, years, **regime cycles**, OOS trades) | `benchmark` |
| `MultipleTestingPanel.js` | DSR value, N (from `trial_ledger`, all strategies/TFs on the symbol), S0; PBO or NA + reason; DoF ratio (informational); link to `GET /ledger` stats | `multiple_testing` |
| `MonteCarloPanel.js` | **Two distributions**: (a) shuffled MDD (p50/p90/p95/p99 — the F-07 planning number), (b) block-bootstrap total PnL (p05/p50/p95) + final-wealth (p05/p50/p95); headline = **median** wealth + prob of profit (both from the bootstrap, where they are real statistics — F-14); mean wealth in small text | `montecarlo` |
| `TimescalePanel.js` | per-timeframe sharpe/MDD/trades + consistency verdict | `timescale` |
| `RegimePanel.js` | bull vs bear: trades, PF, P&L contribution | gate `regime` detail + `gate_report` |
| `SizingPanel.js` | risk chain: 1% risk budget (F-13) ÷ median loss L → `f_risk`; half-Kelly (F-12) → `f_kelly`; **f = min(f_risk, f_kelly, 1.0)** with the binding constraint shown; `kelly_reliable` flag; notional, qty, lot; **`kill_mdd_limit` (the F-27 halt line)**; basis line (OOS n, p, b, L) | `sizing` |
| `ValidationStatus.js` | stage progress (01 §4 stage list) + free-text note; no fake percentage bar | `status` |

### 3.3 `BacktestDashboard.js` (existing) — tab changes

Tabs: **Backtest** (existing) | **Validation** (new: run form + status + the six panels
above) | **History** (existing backtest list + validation list side by side) |
**Risk** (kill-switch status + engage/release, existing `OmsKillAPIView` flow).

Validation run form: strategy dropdown (label = `name`, subtext = `rationale` + `dof`
+ `book_refs` from `GET /strategies`), symbol/exchange/timeframe/dates (existing
fields), parameter inputs **constrained to `param_ranges` values** (selects, not free
text — the "guarded optimization" control: the UI can only pick grid points, never
invent values). Parameters are in **days** (`window_unit: "days"`) and rendered with
the unit (e.g. `entry 40d`, `z_thresh 2.0`). WFA windowing is **not** a form field —
it is derived from the timeframe (F-05 presets, 01 §4.2). MC iterations: min 10000
enforced client-side *and* by the engine floor. "Run validation" button. The frozen
pre-registered thresholds (00 §6) are shown in a collapsible "gate criteria" footer so
the user sees exactly what PASS/FAIL means before running.

### 3.4 Kill-switch UI (Risk tab)

- Status card: engaged?, venues, reason, engaged_at/by (from `GET /oms/kill`).
- Engage: reason (required, ≥ 10 chars) + actor (prefilled with session user) +
  explicit confirm dialog naming the affected venues.
- Release: same guard. Release additionally shows the engage reason so the releaser
  sees why it was engaged.
- **Halt lines (v0.2):** for each approved strategy, show its `kill_mdd_limit`
  (F-27: live MDD exceeding the Monte-Carlo p95 at live size = the defined suspension
  trigger). In v1.5 the DE auto-suspends on breach (F-27) and the Risk tab shows the
  suspension + the release path.
- No other mutation surface anywhere in the UI (anti-feature: no gate override, no
  anonymous writes).

### 3.5 Charts

Reuse the existing chart library already in `frontend/package.json` (inspect
`package.json` at implementation; do not add a new dependency for one histogram — a
bucketed bar chart of the MDD distribution is enough).

## 4. Compose / ops

- WebServer: no new env (TA_ENGINE + DE base URLs already exist in its
  `settings.py`/env).
- TA Engine worker: add `validation` to the Celery queue list
  (`celery -A celery_app worker -Q backtest,validation`) — one line in the compose
  command (01 §10).

## 5. Acceptance

1. Browser → run validation on `donchian_breakout`/BTCUSDT/1h → status progresses
   through stages → VERDICT banner + all panels populated from the DB row (Gates,
   WFA, Benchmark, MultipleTesting, MonteCarlo, Timescale, Regime, Sizing).
2. Refresh mid-run → job re-appears from `ValidationJob`.
3. Kill engage from Risk tab → `GET /oms/kill` (DE) reflects it → TA Engine
   `GET /risk/kill` proxy returns the same state.
4. Approve flow: `needs_review` verdict → approve with reason → `verdict_by` +
   `verdict_reason` visible in the report; approve without reason → 422.
5. Strategy dropdown shows only engine-registered strategies with their rationale;
   parameter selects offer only `param_ranges` values.
