"""Docker entrypoint: runs the pipeline stages in order, or just one with
--stage. Each stage is run exactly the way you'd run it by hand
(python -m src.<stage>), so this adds no new logic of its own -- including
the cache-vs-API preflight count, which run_extraction already prints
before spending any money; it reaches this container's log immediately
because the Dockerfile sets PYTHONUNBUFFERED=1."""

import argparse
import subprocess
import sys

STAGES = ["fetch", "run_extraction", "evaluate", "route", "roi", "charts", "tag_coverage"]


def run_stage(stage: str) -> None:
    subprocess.run([sys.executable, "-m", f"src.{stage}"], check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the filing-extraction pipeline.")
    parser.add_argument("--stage", choices=STAGES, help="run only this stage (default: all, in order)")
    args = parser.parse_args()

    for stage in [args.stage] if args.stage else STAGES:
        print(f"=== {stage} ===")
        run_stage(stage)


if __name__ == "__main__":
    main()
