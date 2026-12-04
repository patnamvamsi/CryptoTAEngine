"""Which strategy code has passed the causality test (biases gate, F-10).

The test suite writes golden_manifest.json: strategy id -> hash of the code that passed.
"""
from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path
from typing import Optional

from strategies.signals.registry import SIGNAL_REGISTRY

APP = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).resolve().parent / "golden_manifest.json"
_SHARED_SOURCES = ("indicators/*.py", "execution_sim/*.py", "strategies/signals/base.py", "market/timebase.py")


def code_hash(strategy_id: str) -> str:
    """The strategy module plus everything every signal strategy runs through."""
    files = [Path(inspect.getfile(SIGNAL_REGISTRY[strategy_id].cls)).resolve()]
    for pattern in _SHARED_SOURCES:
        files += sorted(APP.glob(pattern))
    digest = hashlib.sha256()
    for path in files:
        digest.update(path.relative_to(APP).as_posix().encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def load_manifest(path: Optional[Path] = None) -> dict:
    path = path or MANIFEST
    return json.loads(path.read_text()) if path.exists() else {}


def record_pass(strategy_id: str, path: Optional[Path] = None) -> None:
    path = path or MANIFEST
    manifest = load_manifest(path)
    current = code_hash(strategy_id)
    if manifest.get(strategy_id) != current:
        manifest[strategy_id] = current
        path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def causality_status(strategy_id: str, path: Optional[Path] = None) -> Optional[str]:
    """None when the current code has passed; otherwise the reason it has not."""
    recorded = load_manifest(path).get(strategy_id)
    if recorded is None:
        return "no causality pass recorded"
    if recorded != code_hash(strategy_id):
        return "causality pass is stale: the code has changed"
    return None
