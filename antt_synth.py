#!/usr/bin/env python3
# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""antt-synth: automatic proof synthesis for AnTT.

Usage:
    antt-synth solve FILE.antt          Synthesize proofs for holes in FILE
    antt-synth solve --dry-run FILE     Show what would be solved (no write)
    antt-synth goals FILE.antt          Show open goals
    antt-synth report FILE.antt         Generate a detailed report
    antt-synth solve-project DIR        Solve all .antt files in a project

Options:
    --antt PATH       Path to antt binary (default: antt)
    --timeout SECS    Timeout per tactic attempt (default: 30)
    --tactics LIST    Comma-separated list of tactics to try
    --format FMT      Report format: text, markdown, json (default: text)
    --dry-run         Show results without modifying files
    --no-backup       Don't create .bak files
    --parallel N      Max parallel synthesis workers (default: 1)
    -v, --verbose     Verbose output
    -q, --quiet       Minimal output
    --version         Show version
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from synth import __version__
from synth.cache import TacticCache
from synth.classifier import classify
from synth.config import load_config, merge_cli_args
from synth.discovery import DiscoveryConfig, discover_goals_async, discover_goals_sync
from synth.errors import install_signal_handlers
from synth.lemmas import build_file_context
from synth.log import Logger, get_logger, setup_logger
from synth.parser import parse_goals
from synth.patcher import patch_file
from synth.reporter import (
    build_project_report,
    build_report,
    format_project_report,
    format_report,
)
from synth.tactics import (
    SynthesisResult,
    TacticConfig,
    synthesize_all_async,
    synthesize_all_sync,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="antt-synth",
        description="Automatic proof synthesis for AnTT",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", help="command to run")

    # --- solve ---
    solve_parser = subparsers.add_parser(
        "solve", help="synthesize proofs for holes in a file"
    )
    solve_parser.add_argument("file", type=Path, help="the .antt file")
    _add_common_args(solve_parser)
    solve_parser.add_argument(
        "--dry-run", action="store_true", help="show results without modifying files"
    )
    solve_parser.add_argument(
        "--no-backup", action="store_true", help="don't create .bak files"
    )

    # --- goals ---
    goals_parser = subparsers.add_parser("goals", help="show open goals in a file")
    goals_parser.add_argument("file", type=Path, help="the .antt file")
    _add_common_args(goals_parser)

    # --- report ---
    report_parser = subparsers.add_parser(
        "report", help="synthesize and generate a detailed report"
    )
    report_parser.add_argument("file", type=Path, help="the .antt file")
    _add_common_args(report_parser)
    report_parser.add_argument(
        "--format",
        choices=["text", "markdown", "json"],
        default="text",
        help="report format (default: text)",
    )

    # --- solve-project ---
    project_parser = subparsers.add_parser(
        "solve-project", help="solve all .antt files in a project"
    )
    project_parser.add_argument("directory", type=Path, help="the project directory")
    _add_common_args(project_parser)
    project_parser.add_argument(
        "--dry-run", action="store_true", help="show results without modifying files"
    )
    project_parser.add_argument(
        "--format",
        choices=["text", "markdown", "json"],
        default="text",
        help="report format (default: text)",
    )

    # --- watch ---
    watch_parser = subparsers.add_parser(
        "watch", help="watch a file or directory and re-synthesize on change"
    )
    watch_parser.add_argument("path", type=Path, help="file or directory to watch")
    _add_common_args(watch_parser)
    watch_parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="poll interval in seconds (default: 2)",
    )
    watch_parser.add_argument(
        "--dry-run", action="store_true", help="show results without modifying files"
    )

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return 1

    # Load config: file + env + CLI
    config_path = getattr(args, "config", None)
    search_dir = None
    if hasattr(args, "file"):
        search_dir = args.file.resolve().parent
    elif hasattr(args, "directory"):
        search_dir = args.directory.resolve()
    elif hasattr(args, "path"):
        p = args.path.resolve()
        search_dir = p if p.is_dir() else p.parent
    synth_config = load_config(
        config_path=Path(config_path) if config_path else None,
        search_dir=search_dir,
    )
    synth_config = merge_cli_args(synth_config, args)

    # Initialize logger from merged config
    log = setup_logger(synth_config)
    log.debug("config loaded", config_path=str(synth_config.config_path or "defaults"))

    # Install signal handlers for safe file restoration
    install_signal_handlers()

    # Initialize cache
    cache: TacticCache | None = None
    if synth_config.cache_enabled:
        cache_path = None
        if synth_config.cache_file:
            cache_path = Path(synth_config.cache_file)
        elif search_dir:
            cache_path = search_dir / ".antt-synth-cache.json"
        cache = TacticCache(cache_file=cache_path, enabled=True)
        log.debug("cache initialized", entries=cache.size)

    # Build engine configs from merged config
    disc_config = DiscoveryConfig(
        antt_binary=synth_config.antt_binary,
        timeout=synth_config.timeout_per_tactic * 2,  # discovery gets more time
    )
    tactic_config = TacticConfig(
        timeout_per_tactic=synth_config.timeout_per_tactic,
        max_tactics=synth_config.max_tactics_per_goal,
        enabled_tactics=synth_config.enabled_tactics,
        discovery_config=disc_config,
        cache=cache,
    )

    # Dispatch
    if args.command == "goals":
        return cmd_goals(args, disc_config)
    elif args.command == "solve":
        return cmd_solve(args, disc_config, tactic_config)
    elif args.command == "report":
        return cmd_report(args, disc_config, tactic_config)
    elif args.command == "solve-project":
        return cmd_solve_project(args, disc_config, tactic_config)
    elif args.command == "watch":
        return cmd_watch(args, disc_config, tactic_config)
    else:
        parser.print_help()
        return 1


def cmd_goals(args: argparse.Namespace, disc_config: DiscoveryConfig) -> int:
    """Show open goals in a file."""
    log = get_logger()
    file = args.file.resolve()
    if not file.exists():
        log.error(f"file not found: {file}")
        return 1

    log.info(f"discovering goals in {file.name}...")

    result = discover_goals_sync(file, disc_config)

    if result.has_errors:
        log.error(f"antt error on {file.name} (exit {result.exit_code})")
        error_output = result.stderr or result.stdout
        if len(error_output) > 500:
            error_output = error_output[:500] + f"\n... ({len(error_output) - 500} more bytes)"
        log.error(error_output)
        return 1

    goals = parse_goals(result.stdout)

    if not goals:
        log.info("no open goals found")
        return 0

    for goal in goals:
        category = classify(goal)
        print(f"\n{goal}")
        print(f"    category: {category.name.lower()}")

    print(f"\n{len(goals)} goal(s) found")
    return 0


def cmd_solve(
    args: argparse.Namespace,
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
) -> int:
    """Synthesize proofs for holes in a file."""
    log = get_logger()
    file = args.file.resolve()
    if not file.exists():
        log.error(f"file not found: {file}")
        return 1

    # Build file context for parametric tactic generation
    file_context = build_file_context(file)
    tactic_config.file_context = file_context
    log.debug(
        f"file context: {len(file_context.imports)} imports, "
        f"{len(file_context.local_decls)} local decls"
    )

    # Step 1: discover goals
    log.info(f"discovering goals in {file.name}...")

    discovery = discover_goals_sync(file, disc_config)
    if discovery.has_errors:
        log.error(f"antt error: {discovery.stderr or discovery.stdout}")
        return 1

    goals = parse_goals(discovery.stdout)
    if not goals:
        log.info("no open goals found, nothing to do")
        return 0

    log.info(f"found {len(goals)} goal(s), synthesizing...")

    # Step 2: synthesize
    start = time.monotonic()

    if args.parallel > 1:
        results = asyncio.run(
            synthesize_all_async(file, goals, tactic_config, args.parallel)
        )
    else:
        results = synthesize_all_sync(file, goals, tactic_config)

    elapsed = time.monotonic() - start

    # Step 3: report
    solved = [r for r in results if r.solved]
    unsolved = [r for r in results if not r.solved]

    for r in results:
        log.goal_result(
            goal_name=r.goal.name,
            solved=r.solved,
            tactic=r.tactic,
            attempts=r.num_attempts,
            elapsed=r.elapsed_s,
        )

    # Step 4: patch (unless dry-run)
    if solved and not args.dry_run:
        patches = [p for r in solved if (p := r.to_patch()) is not None]
        backup = not getattr(args, "no_backup", False)
        patch_result = patch_file(file, patches, backup=backup)
        log.info(
            f"patched {len(patch_result.patches_applied)} hole(s) in {file.name}",
            backup=str(patch_result.backup_path) if patch_result.backup_path else "none",
        )
    elif solved and args.dry_run:
        log.info(f"dry run: would patch {len(solved)} hole(s)")

    # Summary
    log.summary(total=len(goals), solved=len(solved), elapsed=elapsed)

    return 0 if not unsolved else 1


def cmd_report(
    args: argparse.Namespace,
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
) -> int:
    """Generate a detailed synthesis report."""
    log = get_logger()
    file = args.file.resolve()
    if not file.exists():
        log.error(f"file not found: {file}")
        return 1

    # Build file context for parametric tactic generation
    file_context = build_file_context(file)
    tactic_config.file_context = file_context

    log.info(f"discovering goals in {file.name}...")

    discovery = discover_goals_sync(file, disc_config)
    if discovery.has_errors:
        log.error(f"antt error: {discovery.stderr or discovery.stdout}")
        return 1

    goals = parse_goals(discovery.stdout)
    if not goals:
        log.info("no open goals found, nothing to report")
        return 0

    log.info(f"found {len(goals)} goal(s), synthesizing...")

    start = time.monotonic()

    if args.parallel > 1:
        results = asyncio.run(
            synthesize_all_async(file, goals, tactic_config, args.parallel)
        )
    else:
        results = synthesize_all_sync(file, goals, tactic_config)

    elapsed = time.monotonic() - start

    report = build_report(file, results, elapsed)
    print(format_report(report, args.format))

    return 0


@dataclass
class _FileResult:
    """Result of solving a single file in a project."""

    file: Path
    num_goals: int = 0
    num_solved: int = 0
    error: str | None = None
    results: list[SynthesisResult] | None = None


def cmd_solve_project(
    args: argparse.Namespace,
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
) -> int:
    """Solve all .antt files in a project directory."""
    log = get_logger()
    directory = args.directory.resolve()
    if not directory.is_dir():
        log.error(f"not a directory: {directory}")
        return 1

    # Find all .antt files (excluding hidden, temp, and backup files)
    antt_files = sorted(
        f
        for f in directory.rglob("*.antt")
        if not f.name.startswith(".")
        and not f.name.endswith(".bak")
        and "_synth_" not in f.name
    )

    if not antt_files:
        log.info("no .antt files found in project")
        return 0

    log.info(f"found {len(antt_files)} .antt file(s) in project")

    total_start = time.monotonic()

    if args.parallel > 1:
        log.info(f"parallel mode: up to {args.parallel} files concurrently")
        file_results = asyncio.run(
            _solve_project_parallel(antt_files, disc_config, tactic_config, args)
        )
    else:
        file_results = _solve_project_sequential(
            antt_files, disc_config, tactic_config, args
        )

    total_elapsed = time.monotonic() - total_start

    # Build project report from per-file results
    file_results_tuples: list[tuple[Path, list[SynthesisResult]]] = []
    for fr in file_results:
        if fr.results is not None:
            file_results_tuples.append((fr.file, fr.results))

    project_report = build_project_report(
        directory=directory,
        file_results=file_results_tuples,
        total_files=len(antt_files),
        elapsed_s=total_elapsed,
    )

    # Print formatted report
    fmt = getattr(args, "format", "text")
    print(format_project_report(project_report, fmt))

    return 0 if project_report.total_unsolved == 0 else 1


def _solve_project_sequential(
    antt_files: list[Path],
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
    args: argparse.Namespace,
) -> list[_FileResult]:
    """Solve files sequentially (original behavior)."""
    log = get_logger()
    file_results: list[_FileResult] = []

    for antt_file in antt_files:
        fr = _solve_single_file_sync(antt_file, disc_config, tactic_config, args)
        file_results.append(fr)

        if fr.error:
            log.warning(f"  {antt_file.name}: {fr.error}")
        elif fr.num_goals == 0:
            log.debug(f"  {antt_file.name}: no holes")
        elif fr.num_solved > 0 and not args.dry_run:
            log.info(f"    solved {fr.num_solved}/{fr.num_goals}, patched")
        elif fr.num_solved > 0:
            log.info(f"    solved {fr.num_solved}/{fr.num_goals} (dry run)")
        else:
            log.warning(f"    solved 0/{fr.num_goals}")

    return file_results


def _solve_single_file_sync(
    antt_file: Path,
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
    args: argparse.Namespace,
) -> _FileResult:
    """Solve a single file synchronously."""
    log = get_logger()

    discovery = discover_goals_sync(antt_file, disc_config)
    if discovery.has_errors:
        return _FileResult(file=antt_file, error="error, skipping")

    goals = parse_goals(discovery.stdout)
    if not goals:
        return _FileResult(file=antt_file)

    log.info(f"  {antt_file.name}: {len(goals)} goal(s)...")

    # Build per-file context (each file gets its own)
    file_context = build_file_context(antt_file)
    file_tactic_config = copy.copy(tactic_config)
    file_tactic_config.file_context = file_context

    results = synthesize_all_sync(antt_file, goals, file_tactic_config)

    solved = [r for r in results if r.solved]
    fr = _FileResult(
        file=antt_file,
        num_goals=len(goals),
        num_solved=len(solved),
        results=results,
    )

    if solved and not args.dry_run:
        patches = [p for r in solved if (p := r.to_patch()) is not None]
        patch_file(antt_file, patches, backup=True)

    return fr


async def _solve_project_parallel(
    antt_files: list[Path],
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
    args: argparse.Namespace,
) -> list[_FileResult]:
    """Solve files in parallel using asyncio with bounded concurrency.

    Each file is independent (different path), so they can be safely
    processed concurrently. Within each file, goals are still processed
    sequentially (they share the same file for in-place patching).
    """
    sem = asyncio.Semaphore(args.parallel)
    log = get_logger()

    async def solve_one(antt_file: Path) -> _FileResult:
        async with sem:
            return await _solve_single_file_async(
                antt_file, disc_config, tactic_config, args
            )

    tasks = [solve_one(f) for f in antt_files]
    file_results = await asyncio.gather(*tasks)

    # Log results in order
    for fr in file_results:
        if fr.error:
            log.warning(f"  {fr.file.name}: {fr.error}")
        elif fr.num_goals == 0:
            log.debug(f"  {fr.file.name}: no holes")
        elif fr.num_solved > 0 and not args.dry_run:
            log.info(f"  {fr.file.name}: solved {fr.num_solved}/{fr.num_goals}, patched")
        elif fr.num_solved > 0:
            log.info(f"  {fr.file.name}: solved {fr.num_solved}/{fr.num_goals} (dry run)")
        else:
            log.warning(f"  {fr.file.name}: solved 0/{fr.num_goals}")

    return list(file_results)


async def _solve_single_file_async(
    antt_file: Path,
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
    args: argparse.Namespace,
) -> _FileResult:
    """Solve a single file asynchronously."""
    log = get_logger()

    discovery = await discover_goals_async(antt_file, disc_config)
    if discovery.has_errors:
        return _FileResult(file=antt_file, error="error, skipping")

    goals = parse_goals(discovery.stdout)
    if not goals:
        return _FileResult(file=antt_file)

    log.info(f"  {antt_file.name}: {len(goals)} goal(s)...")

    # Build per-file context (each file gets its own)
    file_context = build_file_context(antt_file)
    file_tactic_config = copy.copy(tactic_config)
    file_tactic_config.file_context = file_context

    results = await synthesize_all_async(antt_file, goals, file_tactic_config)

    solved = [r for r in results if r.solved]
    fr = _FileResult(
        file=antt_file,
        num_goals=len(goals),
        num_solved=len(solved),
        results=results,
    )

    if solved and not args.dry_run:
        patches = [p for r in solved if (p := r.to_patch()) is not None]
        patch_file(antt_file, patches, backup=True)

    return fr


def cmd_watch(
    args: argparse.Namespace,
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
) -> int:
    """Watch a file or directory for changes and re-synthesize.

    Uses polling to detect mtime changes on .antt files. When a change
    is detected, only the changed file is re-synthesized. The cache is
    shared across runs for instant results on unchanged goals.
    """
    log = get_logger()
    target = args.path.resolve()
    interval = args.interval

    if target.is_file():
        watch_files = [target]
        log.info(f"watching {target.name} (interval: {interval}s)")
    elif target.is_dir():
        watch_files = sorted(
            f
            for f in target.rglob("*.antt")
            if not f.name.startswith(".")
            and not f.name.endswith(".bak")
            and "_synth_" not in f.name
        )
        log.info(
            f"watching {len(watch_files)} .antt file(s) in "
            f"{target.name}/ (interval: {interval}s)"
        )
    else:
        log.error(f"not a file or directory: {target}")
        return 1

    if not watch_files:
        log.error("no .antt files to watch")
        return 1

    # Validate interval
    if interval < 0.1:
        interval = 0.1
        log.warning("interval clamped to minimum 0.1s")
    elif interval > 3600:
        interval = 3600.0
        log.warning("interval clamped to maximum 3600s")

    # Track mtimes for change detection (also acts as the set of watched files)
    mtimes: dict[Path, float] = {}
    for f in watch_files:
        try:
            mtimes[f] = f.stat().st_mtime
        except OSError:
            mtimes[f] = 0.0

    # Initial run on all files with holes
    log.info("initial scan...")
    for f in watch_files:
        _watch_solve_file(f, disc_config, tactic_config, args, log)

    log.info("watching for changes... (Ctrl+C to stop)")

    try:
        while True:
            time.sleep(interval)

            # Snapshot current tracked files to avoid mutation during iteration
            tracked_files = list(mtimes.keys())

            # Check for changes in known files
            changed: list[Path] = []
            for f in tracked_files:
                try:
                    new_mtime = f.stat().st_mtime
                except OSError:
                    continue
                if new_mtime != mtimes.get(f, 0.0):
                    mtimes[f] = new_mtime
                    changed.append(f)

            # Also check for new files (if watching a directory)
            if target.is_dir():
                current_files = sorted(
                    f
                    for f in target.rglob("*.antt")
                    if not f.name.startswith(".")
                    and not f.name.endswith(".bak")
                    and "_synth_" not in f.name
                )
                for f in current_files:
                    if f not in mtimes:
                        try:
                            mtimes[f] = f.stat().st_mtime
                        except OSError:
                            continue
                        changed.append(f)
                        log.info(f"new file detected: {f.name}")

            if changed:
                for f in changed:
                    log.info(f"change detected: {f.name}")
                    _watch_solve_file(f, disc_config, tactic_config, args, log)

    except KeyboardInterrupt:
        log.info("watch stopped")
        return 0


def _watch_solve_file(
    antt_file: Path,
    disc_config: DiscoveryConfig,
    tactic_config: TacticConfig,
    args: argparse.Namespace,
    log: Logger,
) -> None:
    """Solve a single file during watch mode."""
    discovery = discover_goals_sync(antt_file, disc_config)
    if discovery.has_errors:
        log.warning(f"  {antt_file.name}: error")
        return

    goals = parse_goals(discovery.stdout)
    if not goals:
        log.debug(f"  {antt_file.name}: no holes")
        return

    log.info(f"  {antt_file.name}: {len(goals)} goal(s)...")

    file_context = build_file_context(antt_file)
    file_tactic_config = copy.copy(tactic_config)
    file_tactic_config.file_context = file_context

    results = synthesize_all_sync(antt_file, goals, file_tactic_config)

    solved = [r for r in results if r.solved]

    for r in results:
        log.goal_result(
            goal_name=r.goal.name,
            solved=r.solved,
            tactic=r.tactic,
            attempts=r.num_attempts,
            elapsed=r.elapsed_s,
        )

    if solved and not args.dry_run:
        patches = [p for r in solved if (p := r.to_patch()) is not None]
        patch_file(antt_file, patches, backup=True)
        log.info(f"  patched {len(solved)}/{len(goals)} hole(s)")
    elif solved:
        log.info(f"  would patch {len(solved)}/{len(goals)} (dry run)")
    else:
        log.warning(f"  solved 0/{len(goals)}")


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    """Add common arguments to a subcommand parser."""
    parser.add_argument(
        "--config", help="path to antt-synth.toml config file"
    )
    parser.add_argument(
        "--antt", default="antt", help="path to antt binary (default: antt)"
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="timeout per tactic in seconds (default: 30)",
    )
    parser.add_argument(
        "--tactics", help="comma-separated list of tactics to try"
    )
    parser.add_argument(
        "--parallel",
        type=int,
        default=1,
        help="max parallel workers (default: 1)",
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true", help="verbose output"
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="minimal output"
    )


if __name__ == "__main__":
    sys.exit(main())
