# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Generate synthesis reports in various formats."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .tactics import SynthesisResult


@dataclass
class SynthesisReport:
    """Aggregated report for a synthesis run."""

    file: Path
    total_goals: int
    solved: int
    unsolved: int
    results: list[SynthesisResult]
    elapsed_s: float

    @property
    def solve_rate(self) -> float:
        if self.total_goals == 0:
            return 0.0
        return self.solved / self.total_goals

    @property
    def solve_pct(self) -> str:
        return f"{self.solve_rate * 100:.0f}%"


def build_report(
    file: Path,
    results: list[SynthesisResult],
    elapsed_s: float,
) -> SynthesisReport:
    """Build a report from synthesis results."""
    solved = sum(1 for r in results if r.solved)
    return SynthesisReport(
        file=file,
        total_goals=len(results),
        solved=solved,
        unsolved=len(results) - solved,
        results=results,
        elapsed_s=elapsed_s,
    )


def format_text(report: SynthesisReport) -> str:
    """Format report as plain text."""
    lines = []
    lines.append(f"antt-synth report for {report.file.name}")
    lines.append("=" * (len(lines[0])))
    lines.append(f"Goals found:    {report.total_goals:>4}")
    lines.append(f"Goals solved:   {report.solved:>4}  ({report.solve_pct})")
    lines.append(f"Goals unsolved: {report.unsolved:>4}")
    lines.append(f"Time:           {report.elapsed_s:>7.1f}s")
    lines.append("")

    # Solved goals
    solved = [r for r in report.results if r.solved]
    if solved:
        lines.append("Solved:")
        name_width = max(len(r.goal.name) for r in solved)
        func_width = max(len(r.goal.function) for r in solved)
        tactic_width = max(len(r.tactic or "") for r in solved)
        for r in solved:
            lines.append(
                f"  ?{r.goal.name:<{name_width}}  "
                f"{r.goal.function:<{func_width}}  "
                f"{r.tactic:<{tactic_width}}  "
                f"{r.elapsed_s:.1f}s  "
                f"({r.num_attempts} attempt{'s' if r.num_attempts != 1 else ''})"
            )
        lines.append("")

    # Unsolved goals
    unsolved = [r for r in report.results if not r.solved]
    if unsolved:
        lines.append("Unsolved:")
        for r in unsolved:
            lines.append(f"  ?{r.goal.name}  {r.goal.function}")
            lines.append(f"    Goal: {r.goal.goal_type}")
            lines.append(f"    Category: {r.category.name.lower()}")
            if r.attempts:
                tried = ", ".join(
                    f"{a.tactic} ({a.elapsed_s:.1f}s)"
                    for a in r.attempts
                )
                lines.append(f"    Tried: {tried}")
            lines.append("")

    # Tactic distribution
    tactic_counts: dict[str, int] = {}
    for r in report.results:
        if r.solved and r.tactic:
            tactic_counts[r.tactic] = tactic_counts.get(r.tactic, 0) + 1

    if tactic_counts:
        lines.append("Tactics used:")
        for tactic, count in sorted(
            tactic_counts.items(), key=lambda x: -x[1]
        ):
            pct = count / report.total_goals * 100
            lines.append(
                f"  {tactic}: {count}/{report.total_goals} goals ({pct:.0f}%)"
            )

    return "\n".join(lines)


def format_markdown(report: SynthesisReport) -> str:
    """Format report as Markdown."""
    lines = []
    lines.append(f"# antt-synth report: `{report.file.name}`")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|--------|-------|")
    lines.append(f"| Goals found | {report.total_goals} |")
    lines.append(f"| Goals solved | {report.solved} ({report.solve_pct}) |")
    lines.append(f"| Goals unsolved | {report.unsolved} |")
    lines.append(f"| Time | {report.elapsed_s:.1f}s |")
    lines.append("")

    # Solved table
    solved = [r for r in report.results if r.solved]
    if solved:
        lines.append("## Solved")
        lines.append("")
        lines.append("| Goal | Function | Tactic | Time | Attempts |")
        lines.append("|------|----------|--------|------|----------|")
        for r in solved:
            lines.append(
                f"| `?{r.goal.name}` | `{r.goal.function}` | "
                f"`{r.tactic}` | {r.elapsed_s:.1f}s | {r.num_attempts} |"
            )
        lines.append("")

    # Unsolved table
    unsolved = [r for r in report.results if not r.solved]
    if unsolved:
        lines.append("## Unsolved")
        lines.append("")
        for r in unsolved:
            lines.append(f"### `?{r.goal.name}` in `{r.goal.function}`")
            lines.append(f"- **Goal**: `{r.goal.goal_type}`")
            lines.append(f"- **Category**: {r.category.name.lower()}")
            if r.attempts:
                tried = ", ".join(
                    f"`{a.tactic}` ({a.elapsed_s:.1f}s)"
                    for a in r.attempts
                )
                lines.append(f"- **Tried**: {tried}")
            lines.append("")

    return "\n".join(lines)


def format_json(report: SynthesisReport) -> str:
    """Format report as JSON."""
    results_list: list[dict[str, object]] = []

    for r in report.results:
        result_data: dict[str, object] = {
            "goal": {
                "name": r.goal.name,
                "function": r.goal.function,
                "file": r.goal.file,
                "line": r.goal.line,
                "col": r.goal.col,
                "type": r.goal.goal_type,
            },
            "category": r.category.name.lower(),
            "solved": r.solved,
            "tactic": r.tactic,
            "elapsed_s": round(r.elapsed_s, 2),
            "attempts": [
                {
                    "tactic": a.tactic,
                    "success": a.success,
                    "elapsed_s": round(a.elapsed_s, 2),
                    "error": a.error,
                }
                for a in r.attempts
            ],
        }
        results_list.append(result_data)

    data: dict[str, object] = {
        "file": str(report.file),
        "total_goals": report.total_goals,
        "solved": report.solved,
        "unsolved": report.unsolved,
        "solve_rate": report.solve_rate,
        "elapsed_s": round(report.elapsed_s, 2),
        "results": results_list,
    }

    return json.dumps(data, indent=2, ensure_ascii=False)


def format_report(
    report: SynthesisReport,
    fmt: str = "text",
) -> str:
    """Format a report in the specified format.

    Args:
        report: The synthesis report.
        fmt: One of "text", "markdown", "json".

    Returns:
        Formatted report string.
    """
    formatters = {
        "text": format_text,
        "markdown": format_markdown,
        "json": format_json,
    }
    formatter = formatters.get(fmt, format_text)
    return formatter(report)


# --- Project-level reporting ---


@dataclass
class ProjectReport:
    """Aggregated report for a project-wide synthesis run."""

    directory: Path
    file_reports: list[SynthesisReport]
    total_files: int
    files_with_holes: int
    total_goals: int
    total_solved: int
    elapsed_s: float

    @property
    def total_unsolved(self) -> int:
        return self.total_goals - self.total_solved

    @property
    def solve_rate(self) -> float:
        if self.total_goals == 0:
            return 0.0
        return self.total_solved / self.total_goals

    @property
    def solve_pct(self) -> str:
        return f"{self.solve_rate * 100:.0f}%"


def build_project_report(
    directory: Path,
    file_results: list[tuple[Path, list[SynthesisResult]]],
    total_files: int,
    elapsed_s: float,
) -> ProjectReport:
    """Build a project-level report from per-file results.

    Args:
        directory: The project directory.
        file_results: List of (file_path, synthesis_results) pairs.
        total_files: Total number of .antt files found (including those with no holes).
        elapsed_s: Total elapsed time.

    Returns:
        ProjectReport with aggregated data.
    """
    file_reports: list[SynthesisReport] = []
    for file_path, results in file_results:
        if results:
            report = build_report(file_path, results, 0.0)
            file_reports.append(report)

    total_goals = sum(r.total_goals for r in file_reports)
    total_solved = sum(r.solved for r in file_reports)

    return ProjectReport(
        directory=directory,
        file_reports=file_reports,
        total_files=total_files,
        files_with_holes=len(file_reports),
        total_goals=total_goals,
        total_solved=total_solved,
        elapsed_s=elapsed_s,
    )


def format_project_text(report: ProjectReport) -> str:
    """Format a project report as plain text."""
    lines = []
    lines.append(f"antt-synth project report: {report.directory.name}/")
    lines.append("=" * len(lines[0]))
    lines.append(f"Files scanned:  {report.total_files:>4}")
    lines.append(f"Files w/ holes: {report.files_with_holes:>4}")
    lines.append(f"Total goals:    {report.total_goals:>4}")
    lines.append(f"Goals solved:   {report.total_solved:>4}  ({report.solve_pct})")
    lines.append(f"Goals unsolved: {report.total_unsolved:>4}")
    lines.append(f"Time:           {report.elapsed_s:>7.1f}s")
    lines.append("")

    # Per-file breakdown
    if report.file_reports:
        lines.append("Per-file breakdown:")
        name_width = max(len(r.file.name) for r in report.file_reports)
        for r in report.file_reports:
            status = "OK" if r.unsolved == 0 else "PARTIAL"
            lines.append(
                f"  {r.file.name:<{name_width}}  "
                f"{r.solved}/{r.total_goals} solved  "
                f"({status})"
            )
        lines.append("")

    # Tactic distribution across project
    tactic_counts: dict[str, int] = {}
    for fr in report.file_reports:
        for sr in fr.results:
            if sr.solved and sr.tactic:
                tactic_counts[sr.tactic] = tactic_counts.get(sr.tactic, 0) + 1

    if tactic_counts:
        lines.append("Tactics used (project-wide):")
        for tactic, count in sorted(tactic_counts.items(), key=lambda x: -x[1]):
            pct = count / report.total_goals * 100 if report.total_goals else 0
            lines.append(f"  {tactic}: {count} goals ({pct:.0f}%)")

    return "\n".join(lines)


def format_project_markdown(report: ProjectReport) -> str:
    """Format a project report as Markdown."""
    lines = []
    lines.append(f"# antt-synth project report: `{report.directory.name}/`")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|--------|-------|")
    lines.append(f"| Files scanned | {report.total_files} |")
    lines.append(f"| Files with holes | {report.files_with_holes} |")
    lines.append(f"| Total goals | {report.total_goals} |")
    lines.append(f"| Goals solved | {report.total_solved} ({report.solve_pct}) |")
    lines.append(f"| Goals unsolved | {report.total_unsolved} |")
    lines.append(f"| Time | {report.elapsed_s:.1f}s |")
    lines.append("")

    if report.file_reports:
        lines.append("## Per-file breakdown")
        lines.append("")
        lines.append("| File | Solved | Total | Rate | Status |")
        lines.append("|------|--------|-------|------|--------|")
        for r in report.file_reports:
            status = "OK" if r.unsolved == 0 else "PARTIAL"
            lines.append(
                f"| `{r.file.name}` | {r.solved} | {r.total_goals} | {r.solve_pct} | {status} |"
            )
        lines.append("")

    return "\n".join(lines)


def format_project_json(report: ProjectReport) -> str:
    """Format a project report as JSON."""
    files_list: list[dict[str, object]] = []

    for fr in report.file_reports:
        file_data: dict[str, object] = {
            "file": str(fr.file),
            "name": fr.file.name,
            "total_goals": fr.total_goals,
            "solved": fr.solved,
            "unsolved": fr.unsolved,
            "solve_rate": fr.solve_rate,
            "results": [
                {
                    "goal": sr.goal.name,
                    "function": sr.goal.function,
                    "solved": sr.solved,
                    "tactic": sr.tactic,
                    "category": sr.category.name.lower(),
                    "attempts": sr.num_attempts,
                }
                for sr in fr.results
            ],
        }
        files_list.append(file_data)

    data: dict[str, object] = {
        "directory": str(report.directory),
        "total_files": report.total_files,
        "files_with_holes": report.files_with_holes,
        "total_goals": report.total_goals,
        "total_solved": report.total_solved,
        "total_unsolved": report.total_unsolved,
        "solve_rate": report.solve_rate,
        "elapsed_s": round(report.elapsed_s, 2),
        "files": files_list,
    }

    return json.dumps(data, indent=2, ensure_ascii=False)


def format_project_report(
    report: ProjectReport,
    fmt: str = "text",
) -> str:
    """Format a project report in the specified format."""
    formatters = {
        "text": format_project_text,
        "markdown": format_project_markdown,
        "json": format_project_json,
    }
    formatter = formatters.get(fmt, format_project_text)
    return formatter(report)
