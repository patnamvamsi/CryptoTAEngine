"""us_options: plan, selection, fills, expiry, assignment, interest (data/us_options.py)."""
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from data import us_options as uo
from execution_sim.costs import resolve_cost_profile
from execution_sim.simulate import run_model
from tests.helpers.models import Scripted

FEE = uo.COMMISSION + uo.FEES


class FakeChain:
    """liquid(): the given contracts every day; prints(): {(expiry, right, strike): [(ts, open, close)]}."""

    def __init__(self, contracts, prints):
        self.contracts, self.book, self.queries = contracts, prints, 0

    def liquid(self, day):
        return pd.DataFrame([(e, r, k, 100, 1000.0) for e, r, k in self.contracts],
                            columns=["expiry", "right", "strike", "n", "v"])

    def prints(self, expiry, right, strikes, since):
        out = {}
        for k in strikes:
            rows = sorted(self.book.get((expiry, right, float(k)), []))
            out[float(k)] = uo.Prints(np.array([pd.Timestamp(t).value for t, _, _ in rows], dtype="int64"),
                                      np.array([o for _, o, _ in rows]), np.array([c for _, _, c in rows]))
        return out


def _bars(raw, start="2024-03-04", chain=None, plan=None, rates=(), dividends=()):
    idx = pd.bdate_range(start, periods=len(raw))
    p = np.asarray(raw, dtype="float64")
    bars = pd.DataFrame({"open": p, "high": p, "low": p, "close": p, "volume": 1.0}, index=idx)
    bars.attrs["options"] = uo.OptionsTerms("SPY", pd.Series(p, index=idx), dividends=tuple(dividends),
                                            rates=tuple(rates), chain=chain, plan=plan)
    return bars


def _open_utc(d, minute=1):          # March 4-8 2024 is EST: 09:30 ET = 14:30 UTC
    return datetime.combine(d, datetime.min.time()) + timedelta(hours=14, minutes=30 + minute)


def _cost():
    return resolve_cost_profile("us_options")


E = date(2024, 4, 5)


def test_plan_defaults_validation_and_params():
    plan = uo.OptionsPlan()
    assert (plan.structure, plan.dte_min, plan.dte_max, plan.legs) == ("call_debit_spread", 20, 45, 2)
    with pytest.raises(ValueError):
        uo.OptionsPlan(dte_min=1)                         # owner decision: no expiry closer than 2 days
    with pytest.raises(ValueError):
        uo.OptionsPlan(structure="naked_put")             # defined risk only
    params, back = uo.split_params({"lookback_days": 126, **uo.OptionsPlan(otm_pct=2.0).as_params()})
    assert params == {"lookback_days": 126} and back == uo.OptionsPlan(otm_pct=2.0)
    assert uo.OptionsPlan.from_dict({"dte_min": 21.0}).dte_min == 21
    assert uo.OptionsPlan().structure_for(-1) == "put_debit_spread"


def test_ledger_counts_the_plan_as_trial_parameters():
    from validation.ledger import canonical_params
    a = canonical_params("tsmom", {**uo.OptionsPlan().as_params()})
    b = canonical_params("tsmom", {**uo.OptionsPlan(width_pct=3.0).as_params()})
    assert a != b and a["opt_structure"] == "call_debit_spread" and "lookback_days" in a
    assert "opt_structure" not in canonical_params("tsmom", {})


def test_half_spread_and_intrinsic():
    assert uo.half_spread(1.0) == 0.02 and uo.half_spread(2.0) == 0.04
    assert uo.half_spread(3.0) == 0.06 and uo.half_spread(10.0) == pytest.approx(0.2)
    assert uo.half_spread(0.10) == 0.01                   # one tick under $3
    assert uo.intrinsic("C", 500, 510) == 10 and uo.intrinsic("P", 500, 510) == 0


def test_call_debit_spread_pnl_is_exact():
    d1, d3 = date(2024, 3, 5), date(2024, 3, 7)
    prints = {(E, "C", 500.0): [(_open_utc(d1), 10.0, 10.0), (_open_utc(d3), 12.0, 12.0)],
              (E, "C", 510.0): [(_open_utc(d1), 5.0, 5.0), (_open_utc(d3), 6.0, 6.0)]}
    chain = FakeChain([(E, "C", 495.0), (E, "C", 500.0), (E, "C", 505.0), (E, "C", 510.0)], prints)
    bars = _bars([500.0] * 6, chain=chain, plan=uo.OptionsPlan())
    r = run_model(Scripted([1, 1, 0, 0, 0, 0], exchange="us_options"), bars, initial=100_000.0, cost=_cost())
    assert len(r.trades) == 1
    t = r.trades[0]
    # buy 500C 10 + 0.20, sell 510C 5 - 0.10: debit 5.30; max loss 530 + 4 x fee
    n = int(10_000 // (530 + 4 * FEE))
    assert t.qty == n == 18
    # exit: sell 12 - 0.24, buy back 6 + 0.12 = 5.64
    assert t.gross_pnl == pytest.approx(((12 - 6) - (10 - 5)) * 100 * n)
    assert t.slippage_cost == pytest.approx((0.20 + 0.10 + 0.24 + 0.12) * 100 * n)
    assert t.commission == pytest.approx(4 * FEE * n)
    assert t.net_pnl == pytest.approx((5.64 - 5.30) * 100 * n - 4 * FEE * n)
    assert r.final == pytest.approx(100_000.0 + t.net_pnl)
    assert t.notional == pytest.approx((530 + 4 * FEE) * n)
    assert r.diagnostics["options"]["structures"] == 1


def test_entry_without_a_print_in_the_window_is_dropped():
    d1 = date(2024, 3, 5)
    late = _open_utc(d1, minute=20)                       # 20 minutes after the open
    prints = {(E, "C", 500.0): [(late, 10.0, 10.0)], (E, "C", 510.0): [(_open_utc(d1), 5.0, 5.0)]}
    chain = FakeChain([(E, "C", 500.0), (E, "C", 510.0)], prints)
    bars = _bars([500.0] * 6, chain=chain, plan=uo.OptionsPlan())
    r = run_model(Scripted([1, 1, 0, 0, 0, 0], exchange="us_options"), bars, initial=100_000.0, cost=_cost())
    d = r.diagnostics["options"]
    # tried at the open of each bar the underlying is long (bars 1 and 2), never filled
    assert not r.trades and d["dropped_no_print"] == 2 and d["retries"] == 1 and r.final == 100_000.0


def test_expiry_without_late_prints_settles_at_intrinsic_and_cannot_roll():
    e = date(2024, 3, 8)
    d1 = date(2024, 3, 5)
    prints = {(e, "C", 500.0): [(_open_utc(d1), 4.0, 4.0)], (e, "C", 510.0): [(_open_utc(d1), 1.0, 1.0)]}
    chain = FakeChain([(e, "C", 500.0), (e, "C", 510.0)], prints)
    raw = [500.0, 500.0, 504.0, 506.0, 508.0, 508.0, 508.0, 508.0]
    bars = _bars(raw, chain=chain, plan=uo.OptionsPlan(dte_min=2, dte_max=5))
    r = run_model(Scripted([1] * 7 + [0], exchange="us_options"), bars, initial=100_000.0, cost=_cost())
    d = r.diagnostics["options"]
    assert d["expiry_closes"] == 1 and d["settled_at_intrinsic"] == 1
    t = r.trades[0]
    assert t.exit_ref == pytest.approx(8.0)              # 508 close on expiry day: 500C worth 8, 510C 0
    assert t.exit_ts.date() == e
    assert d["dropped_no_contract"] >= 1                   # the roll finds no expiry 2-5 days out


def test_short_put_with_no_extrinsic_is_assigned():
    d1, d3 = date(2024, 3, 5), date(2024, 3, 7)
    # bullish put credit spread: sell 500P (at the money), buy 490P (2% of 500 = 10 lower)
    prints = {(E, "P", 500.0): [(_open_utc(d1), 6.0, 6.0), (_open_utc(d3), 20.0, 20.0)],
              (E, "P", 490.0): [(_open_utc(d1), 3.0, 3.0), (_open_utc(d3), 10.5, 10.5)]}
    chain = FakeChain([(E, "P", 490.0), (E, "P", 500.0)], prints)
    raw = [500.0, 500.0, 495.0, 480.0, 480.0, 480.0]
    bars = _bars(raw, chain=chain, plan=uo.OptionsPlan(structure="put_credit_spread"))
    r = run_model(Scripted([1, 1, 1, 1, 0, 0], exchange="us_options"), bars, initial=100_000.0, cost=_cost())
    d = r.diagnostics["options"]
    assert d["assignments"] == 1
    t = r.trades[0]
    assert t.exit_ts.date() == d3 and t.exit_ref == pytest.approx(-(20.0 - 10.0))   # settled at intrinsic
    # max loss of the spread is width - credit (+ fees): the trade cannot lose more
    assert t.net_pnl >= -t.notional - 1e-6


def test_interest_is_credited_on_cash():
    chain = FakeChain([], {})
    bars = _bars([500.0] * 6, start="2024-02-05", chain=chain, rates=((date(2024, 2, 1), 5.0),))
    r = run_model(Scripted([0] * 6, exchange="us_options"), bars, initial=100_000.0, cost=_cost())
    days = (bars.index[-1] - bars.index[0]).days
    assert r.final == pytest.approx(100_000.0 * (1 + 0.05 / 365) ** days, rel=1e-6)


def test_missing_terms_and_splits_are_refused():
    from execution_sim.costs import PreflightError
    bars = _bars([500.0] * 4)
    with pytest.raises(PreflightError):
        run_model(Scripted([0] * 4, exchange="us_options"), bars, cost=_cost())
    bars.attrs["options"] = uo.OptionsTerms("SPY", bars["close"], splits=(date(2024, 3, 5),), chain=FakeChain([], {}))
    with pytest.raises(PreflightError):
        run_model(Scripted([0] * 4, exchange="us_options"), bars, cost=_cost())


def test_venue_registration():
    from market.timebase import PERIODS_PER_YEAR, SESSION_VENUES, bars_per_day
    from strategies.signals.registry import EXCHANGE_TIMEFRAMES, SIGNAL_REGISTRY, STRICT_VENUES
    from data import us_market
    assert EXCHANGE_TIMEFRAMES["us_options"] == ("1h", "4h", "1d") and "us_options" in STRICT_VENUES
    assert bars_per_day("us_options", "1h") == 7 and PERIODS_PER_YEAR["us_options"] == 252
    assert "us_options" in SESSION_VENUES and us_market.is_us("us_options")
    assert "us_options" in SIGNAL_REGISTRY["tsmom"].venue_fit
    cost = _cost()
    assert cost.key == "us_options:options" and cost.per_contract and cost.charged


def test_entry_is_retried_at_the_next_open():
    d1, d2, d4 = date(2024, 3, 5), date(2024, 3, 6), date(2024, 3, 8)
    prints = {(E, "C", 500.0): [(_open_utc(d2), 10.0, 10.0), (_open_utc(d4), 11.0, 11.0)],
              (E, "C", 510.0): [(_open_utc(d1), 5.0, 5.0), (_open_utc(d2), 5.0, 5.0), (_open_utc(d4), 5.5, 5.5)]}
    chain = FakeChain([(E, "C", 500.0), (E, "C", 510.0)], prints)
    bars = _bars([500.0] * 6, chain=chain, plan=uo.OptionsPlan())
    r = run_model(Scripted([1, 1, 1, 0, 0, 0], exchange="us_options"), bars, initial=100_000.0, cost=_cost())
    d = r.diagnostics["options"]
    assert d["dropped_no_print"] == 1 and d["retries"] == 1 and d["structures"] == 1 and d["rolls"] == 0
    assert r.trades[0].entry_ts.date() == d2 and r.trades[0].exit_ts.date() == d4
