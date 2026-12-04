# 10 — WebServer proxy API and UI

Repo: `../CryptoWebServer` (Django REST + React 17). Design record: `../02`.
**No business rules here.** The engine decides; WebServer carries and displays.

**Before editing:** that repo had uncommitted changes on branch
`react-poc-binance-positions` on 2026-12-04. Run `git status`; if still dirty, ask the
owner how to proceed. Do not stash, revert or commit work you did not write.

## 1. Django

**T-10.1 Helper.** Reuse `_service_headers()`, `_de_url()`, `_proxy_de()`. Generalise
the last into `_proxy(response)` with the same envelope
`{"success", "data"}` / `{"success": false, "error", "detail"}`; upstream 4xx pass
through, upstream 5xx and connection errors → 502. Existing views keep their behaviour.

**T-10.2 Views and URLs** (`home/views.py`, `home/urls.py`; paths under `/api/`;
default JWT authentication stays on every one):

| Path | Methods | Upstream (TA Engine unless stated) |
|---|---|---|
| `validation/run` | POST | `/validation/run` |
| `validation/history` | GET | `/validation` |
| `validation/profiles` | GET, POST | `/validation/profiles` |
| `validation/profiles/<id>/promote` | POST | same |
| `validation/<id>/status` | GET | same |
| `validation/<id>` | GET | same |
| `validation/<id>/approve` | POST | same |
| `ledger` | GET | `/ledger` |
| `costs/profile` | GET | `/costs/profile` |

Declare literal paths before `<id>` paths. Kill status uses the existing `oms/kill`
view (Decision Engine).

**T-10.3 Actor is server-side.** For `approve`, `profiles` POST, `promote`, and
`oms/kill` POST, overwrite any client `actor` with `request.user.username`. `reason`
must be a string of ≥ 10 characters after trimming, else 422 without calling upstream
(for kill POST this tightens the existing view).

**T-10.4 Model** `ValidationJob` (migration):
`id CharField(64, pk)`, `user FK`, `strategy, symbol, exchange, timeframe, kind,
profile_id CharField`, `status CharField(16, default='queued')`,
`verdict CharField(16, null=True, blank=True)`, `created_at`. Created on 202 from
`run`; status/verdict refreshed whenever status or report is fetched. History merges
engine items with the user's rows (engine wins).

**T-10.5 Strategy choice.** `BacktestSubmitSerializer.strategy` becomes
`CharField(max_length=64)` validated against the engine's `/backtest/strategies`
(cached 60 s; engine unreachable → 502, not "invalid strategy").

## 2. React (`frontend/src/components/`)

Add under `validation/`:

| Component | Shows |
|---|---|
| `ValidationForm` | strategy (name, rationale, DoF, book refs), symbol, exchange, timeframe, dates, profile selector; parameters as `<select>` limited to grid values, labelled with units; no window or iteration inputs; collapsible "gate criteria" read from the selected profile |
| `ValidationStatus` | stage name and note; polls every 5 s; stops on completed/failed; no percentage bar |
| `VerdictBanner` | approved green, needs_review amber, rejected red; **EXPLORATORY** label when `run_class=exploratory`; approve button only for needs_review and not exploratory |
| `GatesPanel` | one card per gate: rule, name, hard/soft, status, actual vs threshold, detail, book ref, NA reason |
| `WalkForwardPanel` | per-window IS/OOS dates, Sharpe, PF, trades, params; WFE, trade floors, variants tested, parameter stability, candidate params |
| `BenchmarkPanel`, `MultipleTestingPanel`, `MonteCarloPanel`, `TimescalePanel`, `RegimePanel`, `SizingPanel` | the matching report block; Monte Carlo shows both distributions, headline median wealth and probability of profit; sizing shows all four terms, binding one, `kill_line`, basis |
| `DisclosuresList` | `bias_disclosures`, sample disclosure, profiles seen on symbol |
| `ProfilesScreen` | list, clone, edit, diff against baseline with setting class, promote with reason |
| `ApproveDialog`, `KillPanel` | confirm dialogs naming the effect; kill release shows engage reason |

`BacktestDashboard.js`: tabs **New Backtest · Validation · History · Profiles · Risk**.
Every panel must render a report with that block `null` (partial or failed runs) as
"not available" with the reason. API calls use `apiFetch`. No new npm dependencies.
Fractions are formatted as percentages at display only.

## 3. Test criteria

Django (`home/tests.py`, upstream mocked):

| ID | Test | Expected |
|---|---|---|
| AT-10.1 | each new route without token | 401 |
| AT-10.2 | approve with client `actor:"someoneelse"` | upstream receives the session username |
| AT-10.3 | approve / kill with 5-char reason | 422; upstream not called |
| AT-10.4 | run → 202 | `ValidationJob` row |
| AT-10.5 | upstream 409 / 500 / timeout | 409 / 502 / 502 envelopes |
| AT-10.6 | `SERVICE_API_KEY` set | header sent upstream; never present in any response |
| AT-10.7 | `profiles` GET not captured by `<id>` route | profile list |
| AT-10.8 | submit strategy `donchian_breakout` | accepted; unknown → 400 |

Django tests need a test database: if Postgres is unavailable, add a settings module
`CryptoWebServer/test_settings.py` using SQLite.

Frontend: `npm run build` succeeds (AT-10.9). Manual checklist, with a screenshot each
(AT-10.10): run → progress → all panels; reload mid-run keeps the job; approve flow;
exploratory run has no approve button; parameter inputs offer only grid values;
failed run shows its error; kill engage/release round trip.
