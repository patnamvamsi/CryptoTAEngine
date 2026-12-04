import json

import numpy as np
import pandas as pd
import pytest

from tests.helpers.synth import bars_from_closes, gbm_bars, regime_bars
from validation.schemas import GateRecord, GateStatus, to_jsonable


def _record(**over):
    base = dict(gate="g", rule="F-00", hard=True, name="n", status=GateStatus.PASS,
                metric="m", actual=1.0, threshold=0.5, detail="", book_ref="")
    base.update(over)
    return GateRecord(**base)


def test_at_01_1_bars_from_closes():
    bars = bars_from_closes([10, 12, 11])
    assert bars.open.tolist() == [10, 10, 12]
    assert bars.high.tolist() == [10, 12, 12]
    assert bars.low.tolist() == [10, 10, 11]
    assert bars.index.name == "timestamp"


def test_at_01_2_gbm_is_seeded_and_consistent():
    a, b = gbm_bars(100, seed=7), gbm_bars(100, seed=7)
    pd.testing.assert_frame_equal(a, b)
    assert (a.low <= a[["open", "close"]].min(axis=1)).all()
    assert (a.high >= a[["open", "close"]].max(axis=1)).all()
    assert (a[["open", "high", "low", "close"]] > 0).all().all()


def test_regime_bars_concatenates_segments():
    bars = regime_bars([(10, 0.01, 0.02), (5, -0.01, 0.02)], seed=3, freq="4h")
    assert len(bars) == 15 * 6
    assert bars.index.is_monotonic_increasing
    assert np.isclose(bars.open.iloc[60], bars.close.iloc[59])


def test_at_01_3_na_requires_reason():
    with pytest.raises(ValueError):
        _record(status=GateStatus.NA, na_reason=None)
    assert _record(status=GateStatus.NA, na_reason="no data").na_reason == "no data"


def test_at_01_4_nan_serialises_as_null():
    text = json.dumps(to_jsonable(_record(actual=float("nan"), threshold=float("inf"))))
    assert '"actual": null' in text
    assert '"threshold": null' in text
    assert '"status": "PASS"' in text


def test_booleans_stay_booleans():
    from backtesting.serialize import jsonable

    assert json.dumps(jsonable({"a": True, "b": np.bool_(False), "c": 1})) == '{"a": true, "b": false, "c": 1}'
