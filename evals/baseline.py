"""Write the CI baselines from a finished full run.

  .venv/bin/python -m evals.baseline evals/results/full-<stamp>

CI's smoke job compares each pull request's 20 calls with evals/baseline-smoke.json
and fails on a regression. The 20 smoke scenarios are also part of the full 100,
so instead of paying for a separate smoke run, the smoke baseline is made from
those same 20 calls inside the full run (same scenarios, same code, same day).
The full run's own metrics become evals/baseline-full.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from evals import report
from evals.run import baseline_path
from evals.scenarios import load, smoke_subset


def smoke_results(results: list[dict]) -> list[dict]:
    """The results that belong to the 20 scenarios CI runs."""
    ids = {s.id for s in smoke_subset(load())}
    return [r for r in results if r["scenario_id"] in ids]


def write_baselines(run_dir: Path) -> tuple[dict, dict]:
    results = json.loads((run_dir / "results.json").read_text())
    full = report.aggregate(results)
    smoke = report.aggregate(smoke_results(results))
    baseline_path("full").write_text(json.dumps(full, indent=1))
    baseline_path("smoke").write_text(json.dumps(smoke, indent=1))
    return full, smoke


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(2)
    full, smoke = write_baselines(Path(sys.argv[1]))
    for name, m in (("full", full), ("smoke", smoke)):
        print(f"{name}: {m['calls']} calls, slot accuracy {m['slot_accuracy']}, "
              f"latency p50 {m['latency_ms']['client_p50']} ms -> {baseline_path(name)}")


if __name__ == "__main__":
    main()
