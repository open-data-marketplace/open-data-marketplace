"""Analyze an existing scan; no remote discovery, tuning or extra scans."""

import argparse
from pathlib import Path

from app.core.database import model_registry as _models  # noqa: F401
from app.core.database.session import SessionLocal
from app.source_systems.benchmark_reporting import analyze_run


def main() -> None:
    # Every benchmark supplies its workload manifest and exact-validity link; older evidence remains explicitly incomplete.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=int)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dataset")
    parser.add_argument(
        "--scenario",
        choices=("initial", "unchanged", "incremental", "recovery", "cancelled"),
    )
    parser.add_argument("--validity", type=Path)
    parser.add_argument("--raw-evidence")
    args = parser.parse_args()
    with SessionLocal() as db:
        print(
            analyze_run(
                db,
                args.run_id,
                args.output,
                dataset=args.dataset,
                scenario=args.scenario,
                validity=args.validity,
                raw_evidence=args.raw_evidence,
            )
        )


if __name__ == "__main__":
    main()
