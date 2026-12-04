"""Skip tests that need services or long runs unless explicitly enabled."""
import os

import pytest


def pytest_collection_modifyitems(config, items):
    gates = (("integration", "RUN_INTEGRATION"), ("slow", "RUN_SLOW"))
    for marker, env in gates:
        if os.environ.get(env) == "1":
            continue
        skip = pytest.mark.skip(reason=f"set {env}=1 to run {marker} tests")
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)
