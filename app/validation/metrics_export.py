"""Prometheus text built from database counts, so API and worker agree."""
from __future__ import annotations

from collections import Counter

from sqlalchemy import func

from validation.store import TrialLedger, ValidationRun


def _label(value) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def _line(name: str, labels: dict, value) -> str:
    inner = ",".join(f'{k}="{_label(v)}"' for k, v in labels.items())
    return f"{name}{{{inner}}} {value}"


def render(session) -> str:
    lines = ["# TYPE validation_runs_total counter"]
    grouped = session.query(ValidationRun.status, ValidationRun.verdict, func.count()).group_by(
        ValidationRun.status, ValidationRun.verdict)
    lines += [_line("validation_runs_total", {"status": s, "verdict": v or "none"}, n) for s, v, n in grouped]

    failures, totals, counts = Counter(), Counter(), Counter()
    for gates, sample in session.query(ValidationRun.gate_report, ValidationRun.sample_disclosure):
        failures.update(g["gate"] for g in gates or [] if g["status"] == "FAIL")
        for stage, ms in ((sample or {}).get("timings") or {}).items():
            totals[stage] += ms / 1000.0
            counts[stage] += 1
    lines.append("# TYPE gate_failures_total counter")
    lines += [_line("gate_failures_total", {"gate": g}, n) for g, n in sorted(failures.items())]

    lines.append("# TYPE trial_ledger_rows_total counter")
    ledger = session.query(TrialLedger.symbol, func.count()).group_by(TrialLedger.symbol)
    lines += [_line("trial_ledger_rows_total", {"symbol": s}, n) for s, n in ledger]

    lines.append("# TYPE validation_stage_seconds summary")
    for stage in sorted(totals):
        lines.append(_line("validation_stage_seconds_sum", {"stage": stage}, round(totals[stage], 3)))
        lines.append(_line("validation_stage_seconds_count", {"stage": stage}, counts[stage]))
    return "\n".join(lines) + "\n"
