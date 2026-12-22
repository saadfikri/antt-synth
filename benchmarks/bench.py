#!/usr/bin/env python3
# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Benchmarking suite for antt-synth.

Runs synthesis on all test fixture files and records timing,
solve rates, and tactic distribution. Outputs results as JSON
for regression tracking.

Usage:
    python benchmarks/bench.py                     # run all benchmarks
    python benchmarks/bench.py --fixtures-dir DIR  # custom fixtures
    python benchmarks/bench.py --output results/   # save results
    python benchmarks/bench.py --compare OLD NEW   # compare two runs
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from synth.discovery import DiscoveryConfig, discover_goals_sync
from synth.log import Level, LogConfig, setup_logger
from synth.parser import parse_goals
from synth.tactics import TacticConfig, synthesize_all_sync


@dataclass
class FileResult:
    """Benchmark result for a single file."""

    file: str
    total_goals: int
    solved: int
    unsolved: int
    elapsed_s: float
    tactic_distribution: dict[str, int] = field(default_factory=dict)
    per_goal: list[dict] = field(default_factory=list)


@dataclass
class BenchmarkResult:
    """Full benchmark run result."""

    timestamp: str
    antt_binary: str
    total_files: int
    total_goals: int
    total_solved: int
    total_elapsed_s: float
    files: list[FileResult] = field(default_factory=list)

    @property
    def solve_rate(self) -> float:
        return self.total_solved / self.total_goals if self.total_goals > 0 else 0.0

    def to_dict(self) -> dict:
        d = {
            "timestamp": self.timestamp,
            "antt_binary": self.antt_binary,
            "total_files": self.total_files,
            "total_goals": self.total_goals,
            "total_solved": self.total_solved,
            "solve_rate": round(self.solve_rate, 4),
            "total_elapsed_s": round(self.total_elapsed_s, 2),
            "files": [],
        }
        for fr in self.files:
            d["files"].append({
                "file": fr.file,
                "total_goals": fr.total_goals,
                "solved": fr.solved,
                "unsolved": fr.unsolved,
                "elapsed_s": round(fr.elapsed_s, 2),
                "tactic_distribution": fr.tactic_distribution,
                "per_goal": fr.per_goal,
            })
        return d


def run_benchmark(
    fixtures_dir: Path,
    antt_binary: str = "antt",
    timeout: float = 30.0,
) -> BenchmarkResult:
    """Run benchmarks on all .antt files in fixtures_dir.

    Args:
        fixtures_dir: Directory containing .antt test fixtures.
        antt_binary: Path to the antt binary.
        timeout: Timeout per tactic in seconds.

    Returns:
        BenchmarkResult with timing and solve data.
    """
    disc_config = DiscoveryConfig(
        antt_binary=antt_binary,
        timeout=timeout * 2,
    )
    tactic_config = TacticConfig(
        timeout_per_tactic=timeout,
        discovery_config=disc_config,
    )

    # Find fixture files (skip Lib.antt which is just module declarations)
    antt_files = sorted(
        f for f in fixtures_dir.glob("*.antt")
        if f.name != "Lib.antt"
        and not f.name.startswith(".")
        and not f.name.endswith(".bak")
    )

    result = BenchmarkResult(
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        antt_binary=antt_binary,
        total_files=len(antt_files),
        total_goals=0,
        total_solved=0,
        total_elapsed_s=0.0,
    )

    total_start = time.monotonic()

    for antt_file in antt_files:
        print(f"  benchmarking {antt_file.name}...", end="", flush=True)
        file_start = time.monotonic()

        discovery = discover_goals_sync(antt_file, disc_config)
        if discovery.has_errors:
            print(f" ERROR: {discovery.stderr[:80]}")
            continue

        goals = parse_goals(discovery.stdout)
        if not goals:
            print(" (no goals)")
            continue

        synth_results = synthesize_all_sync(antt_file, goals, tactic_config)
        file_elapsed = time.monotonic() - file_start

        solved = [r for r in synth_results if r.solved]
        tactic_dist: dict[str, int] = {}
        per_goal = []

        for r in synth_results:
            per_goal.append({
                "name": r.goal.name,
                "function": r.goal.function,
                "category": r.category.name.lower(),
                "solved": r.solved,
                "tactic": r.tactic,
                "attempts": r.num_attempts,
                "elapsed_s": round(r.elapsed_s, 3),
            })
            if r.solved and r.tactic:
                tactic_dist[r.tactic] = tactic_dist.get(r.tactic, 0) + 1

        file_result = FileResult(
            file=antt_file.name,
            total_goals=len(goals),
            solved=len(solved),
            unsolved=len(goals) - len(solved),
            elapsed_s=file_elapsed,
            tactic_distribution=tactic_dist,
            per_goal=per_goal,
        )

        result.files.append(file_result)
        result.total_goals += len(goals)
        result.total_solved += len(solved)

        pct = len(solved) / len(goals) * 100 if goals else 0
        print(f" {len(solved)}/{len(goals)} ({pct:.0f}%) in {file_elapsed:.1f}s")

    result.total_elapsed_s = time.monotonic() - total_start
    return result


def compare_results(old_path: Path, new_path: Path) -> str:
    """Compare two benchmark results and produce a diff report.

    Args:
        old_path: Path to old benchmark JSON.
        new_path: Path to new benchmark JSON.

    Returns:
        Human-readable comparison string.
    """
    with open(old_path, encoding="utf-8") as f:
        old = json.load(f)
    with open(new_path, encoding="utf-8") as f:
        new = json.load(f)

    lines = ["Benchmark Comparison", "=" * 40]
    lines.append(f"Old: {old['timestamp']}  New: {new['timestamp']}")
    lines.append("")

    # Overall
    old_rate = old.get("solve_rate", 0)
    new_rate = new.get("solve_rate", 0)
    delta_rate = new_rate - old_rate
    lines.append(f"Solve rate: {old_rate:.1%} -> {new_rate:.1%} ({delta_rate:+.1%})")

    old_time = old.get("total_elapsed_s", 0)
    new_time = new.get("total_elapsed_s", 0)
    speedup = old_time / new_time if new_time > 0 else 0
    lines.append(f"Time: {old_time:.1f}s -> {new_time:.1f}s ({speedup:.2f}x)")
    lines.append("")

    # Per-file
    old_files = {f["file"]: f for f in old.get("files", [])}
    new_files = {f["file"]: f for f in new.get("files", [])}

    for name in sorted(set(old_files) | set(new_files)):
        of = old_files.get(name, {})
        nf = new_files.get(name, {})
        old_solved = of.get("solved", 0)
        new_solved = nf.get("solved", 0)
        old_total = of.get("total_goals", 0)
        new_total = nf.get("total_goals", 0)
        lines.append(
            f"  {name}: {old_solved}/{old_total} -> {new_solved}/{new_total}"
        )

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run antt-synth benchmarks",
    )
    parser.add_argument(
        "--fixtures-dir",
        type=Path,
        default=Path(__file__).parent.parent / "tests" / "fixtures",
        help="directory containing .antt test fixtures",
    )
    parser.add_argument(
        "--antt",
        default="antt",
        help="path to antt binary",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="timeout per tactic in seconds",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="directory to save benchmark results",
    )
    parser.add_argument(
        "--compare",
        nargs=2,
        type=Path,
        metavar=("OLD", "NEW"),
        help="compare two benchmark result files",
    )

    args = parser.parse_args()

    # Setup minimal logger
    setup_logger(LogConfig(level=Level.WARNING, color=True))

    if args.compare:
        print(compare_results(args.compare[0], args.compare[1]))
        return 0

    print("antt-synth benchmark")
    print(f"  fixtures: {args.fixtures_dir}")
    print(f"  binary:   {args.antt}")
    print(f"  timeout:  {args.timeout}s")
    print()

    result = run_benchmark(
        fixtures_dir=args.fixtures_dir,
        antt_binary=args.antt,
        timeout=args.timeout,
    )

    # Summary
    print()
    print("Results:")
    print(f"  Files:      {result.total_files}")
    print(f"  Goals:      {result.total_goals}")
    print(f"  Solved:     {result.total_solved} ({result.solve_rate:.0%})")
    print(f"  Time:       {result.total_elapsed_s:.1f}s")

    # Save results
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
        output_file = args.output / f"bench_{time.strftime('%Y%m%d_%H%M%S')}.json"
        with open(output_file, "w", encoding="utf-8") as f:
            json.dump(result.to_dict(), f, indent=2, ensure_ascii=False)
        print(f"\n  Results saved to {output_file}")

    # Also print JSON to stdout for piping
    if not args.output:
        print()
        print(json.dumps(result.to_dict(), indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    sys.exit(main())
