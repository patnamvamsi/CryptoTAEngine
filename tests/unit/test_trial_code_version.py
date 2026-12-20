"""Per-trial code version (owner decision 2026-12-20): a trial's cached series survives
changes to other strategies and to the registries, not to its own or shared code."""
import shutil

import pytest

from validation import trials


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for folder in ("strategies", "execution_sim", "indicators"):
        shutil.copytree(trials.APP / folder, tmp_path / folder,
                        ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(trials, "APP", tmp_path)
    trials.trial_code_version.cache_clear()
    yield tmp_path
    trials.trial_code_version.cache_clear()


def _versions():
    trials.trial_code_version.cache_clear()
    return {s: trials.trial_code_version(s) for s in ("turtle_s1", "keltner_trend", "rsi")}


def _touch(path):
    path.write_text(path.read_text() + "\n# edited\n")


def test_other_strategy_edit_keeps_version(tree):
    before = _versions()
    _touch(tree / "strategies/signals/keltner_trend.py")
    after = _versions()
    assert after["keltner_trend"] != before["keltner_trend"]
    assert after["turtle_s1"] == before["turtle_s1"]
    assert after["rsi"] == before["rsi"]


def test_new_strategy_and_registry_edit_keep_version(tree):
    before = _versions()
    (tree / "strategies/signals/brand_new.py").write_text("X = 1\n")
    _touch(tree / "strategies/signals/registry.py")
    _touch(tree / "strategies/registry.py")
    assert _versions() == before


@pytest.mark.parametrize("shared", ["indicators/core.py", "execution_sim/simulate.py"])
def test_shared_engine_edit_changes_every_version(tree, shared):
    before = _versions()
    _touch(tree / shared)
    after = _versions()
    assert all(after[s] != before[s] for s in before)


def test_imported_strategy_module_changes_dependants(tree):
    before = _versions()
    _touch(tree / "strategies/signals/base.py")
    after = _versions()
    assert after["turtle_s1"] != before["turtle_s1"]
    assert after["keltner_trend"] != before["keltner_trend"]
    assert after["rsi"] == before["rsi"]          # legacy strategies do not import it
    _touch(tree / "strategies/signals/order_rules.py")
    later = _versions()
    assert later["turtle_s1"] != after["turtle_s1"]
    assert later["keltner_trend"] == after["keltner_trend"]


def test_variant_includes_components(tree):
    variant = trials.trial_code_version("donchian_breakout+FL05")
    plain = trials.trial_code_version("donchian_breakout")
    _touch(tree / "strategies/signals/components.py")
    trials.trial_code_version.cache_clear()
    assert trials.trial_code_version("donchian_breakout+FL05") != variant
    assert trials.trial_code_version("donchian_breakout") == plain
