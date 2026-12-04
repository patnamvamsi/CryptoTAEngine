"""AT-08.16 and AT-08.17: what the whole pipeline says about data with a known answer."""
import json
import logging
import os
from concurrent.futures import ProcessPoolExecutor

import pandas as pd
import pytest

from market import bars as bars_module
from tests.helpers.db import sqlite_sessions
from tests.helpers.provider import FrameProvider
from tests.helpers.synth import gbm_bars, regime_bars
from validation import pipeline
from validation.profiles import BASELINE_ID, ensure_baseline

pytestmark = pytest.mark.slow
DAYS = 3100
SEEDS = int(os.environ.get("CONTROL_SEEDS", "100"))


def validate(bars):
    """A full baseline run with a fresh ledger."""
    bars_module.clear_cache()
    sessions = sqlite_sessions()
    session = sessions()
    profile = ensure_baseline(session)
    assert profile.id == BASELINE_ID
    run_id = pipeline.new_run(session, strategy="donchian_breakout", symbol="BTCUSDT", exchange="binance",
                              timeframe="1d", start="2017-08-17", end="2025-12-31", profile=profile).id
    return pipeline.run_validation(run_id, sessions, FrameProvider(bars), engine="reference")


def dated(bars):
    bars.index = pd.date_range("2017-08-17", periods=len(bars), freq=bars.index[1] - bars.index[0],
                               name="timestamp")
    return bars


def outcome(seed):
    logging.disable(logging.CRITICAL)
    # Hourly source so that all three timescales can be evaluated.
    report = validate(dated(gbm_bars(DAYS * 24, seed=seed, freq="1h")))
    gates = report["gates"] or []
    return {"seed": seed, "status": report["status"], "verdict": report["verdict"],
            "error": report["error_message"],
            "failed": [g["gate"] for g in gates if g["status"] == "FAIL"],
            "na": [g["gate"] for g in gates if g["status"] == "NA"]}


def test_at_08_16_random_walks_are_not_approved(capsys):
    with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 2)) as pool:
        results = list(pool.map(outcome, range(SEEDS)))
    assert all(r["status"] == "completed" for r in results), [r for r in results if r["status"] != "completed"][:3]
    verdicts = pd.Series([r["verdict"] for r in results]).value_counts().to_dict()
    failures = pd.Series([g for r in results for g in r["failed"]]).value_counts().to_dict()
    unavailable = pd.Series([g for r in results for g in r["na"]]).value_counts().to_dict()
    with capsys.disabled():
        print("\nAT-08.16", json.dumps({"seeds": SEEDS, "verdicts": verdicts, "failed_gates": failures,
                                        "na_gates": unavailable}))
    assert verdicts.get("approved", 0) <= 0.05 * SEEDS


def test_at_08_17_trending_series_is_reported(capsys):
    segments = [(200, 0.006, 0.03), (150, -0.006, 0.03)] * 9
    bars = dated(regime_bars(segments, seed=3, freq="1h").iloc[:DAYS * 24])
    report = validate(bars)
    assert report["status"] == "completed", report["error_message"]
    with capsys.disabled():
        print("\nAT-08.17", report["verdict"], json.dumps(
            {g["gate"]: [g["status"], g["actual"]] for g in report["gates"]}))
