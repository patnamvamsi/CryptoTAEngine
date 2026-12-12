"""AT-08.18 and 09 §5: full validation runs on real BTCUSDT daily data.

Uses the configured database and writes validation, cache and ledger rows to it. Every
combination evaluated is counted in the trial ledger. Reports are saved to
VALIDATION_REPORT_DIR when it is set. VALIDATION_END overrides the specified end date, for
use when the data cannot support it; such a run is not AT-08.18.
"""
import json
import os
import time

import pytest

from data.providers.shared_timescale_provider import SharedTimescaleProvider
from data.storage.database import db_manager
from strategies.signals.registry import SIGNAL_REGISTRY
from validation import pipeline
from validation.profiles import ensure_baseline
from validation.store import create_validation_tables

pytestmark = pytest.mark.integration
END = os.environ.get("VALIDATION_END", "2025-12-31")
FILLED = ("gates", "wfa", "benchmark", "montecarlo", "timescale", "multiple_testing", "sizing",
          "bias_disclosures", "sample_disclosure", "candidate_params", "base_reference")


def sessions():
    if db_manager.SessionLocal is None:
        db_manager.initialize()
        create_validation_tables(db_manager.engine)
    return db_manager.SessionLocal()


@pytest.mark.parametrize("strategy", ["ma_cross"] + sorted(set(SIGNAL_REGISTRY) - {"ma_cross"}))
def test_at_08_18_full_run_on_real_data(strategy):
    session = sessions()
    symbol = "ETHUSDT|BTCUSDT" if SIGNAL_REGISTRY[strategy].legs > 1 else "BTCUSDT"   # file 15 pairs
    run_id = pipeline.new_run(session, strategy=strategy, symbol=symbol, exchange="binance",
                              timeframe="1d", start="2017-08-17", end=END,
                              profile=ensure_baseline(session)).id
    session.close()
    started = time.time()
    report = pipeline.run_validation(run_id, sessions, SharedTimescaleProvider())
    seconds = time.time() - started
    folder = os.environ.get("VALIDATION_REPORT_DIR")
    if folder:
        with open(os.path.join(folder, f"{strategy}.json"), "w") as handle:
            json.dump({**report, "runtime_s": seconds}, handle, indent=2)
    print(strategy, report["status"], report["verdict"], round(seconds), "s")
    assert report["status"] == "completed", report["error_message"]
    assert all(report[key] is not None for key in FILLED)
    assert seconds <= 14400
