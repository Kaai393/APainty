"""Measure a small agent work loop, including object storage and PNG encoding."""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import tempfile
import time
from pathlib import Path

from apainty import Project, __version__


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=5)
    args = parser.parse_args()
    if not 2 <= args.iterations <= 100:
        parser.error("--iterations must be 2..100")
    with tempfile.TemporaryDirectory() as folder:
        project = Project(Path(folder) / "benchmark.apaint")
        project.run("new 1024x1024 bg=#efe5cf seed=72")
        tests = {
            "ink_pass": 'stroke brush=ink color=#625418 size=11 pts="30,50 245,348 623,697 918,250"',
            "bristle_pass": 'stroke brush=oil color=#a85441 size=43 pts="100,500 423,179 719,414"',
            "region_proof": "view at=315,381 zoom=3 size=480x480",
            "full_proof": "view max=640",
            "info": "info brief=1",
        }
        medians = {}
        for name, command in tests.items():
            times = []
            for _ in range(args.iterations):
                start = time.perf_counter_ns()
                project.run(command)
                times.append((time.perf_counter_ns() - start) / 1e6)
            medians[name] = round(statistics.median(times), 2)
        print(
            json.dumps(
                {
                    "version": __version__,
                    "platform": platform.platform(),
                    "python": platform.python_version(),
                    "iterations": args.iterations,
                    "median_ms": medians,
                    "objects": project.run("verify")["results"][0],
                },
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
