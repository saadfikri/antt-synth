# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the report generator."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from synth.classifier import GoalCategory
from synth.parser import Goal, Hypothesis
from synth.reporter import (
    build_project_report,
    build_report,
    format_json,
    format_markdown,
    format_project_json,
    format_project_markdown,
    format_project_report,
    format_project_text,
    format_report,
    format_text,
)
from synth.tactics import SynthesisResult, TacticAttempt


def _make_result(
    name: str,
    function: str,
    solved: bool,
    tactic: str | None = None,
    goal_type: str = "n ≡ n",
    category: GoalCategory = GoalCategory.ARITHMETIC,
    elapsed: float = 1.0,
    attempts: int = 1,
) -> SynthesisResult:
    """Helper to create SynthesisResult for testing."""
    goal = Goal(
        file="test.antt",
        line=1,
        col=1,
        name=name,
        function=function,
        hypotheses=[Hypothesis(name="n", type="ℕ")],
        goal_type=goal_type,
    )
    result = SynthesisResult(
        goal=goal,
        category=category,
        solved=solved,
        tactic=tactic,
        elapsed_s=elapsed,
    )
    if solved and tactic:
        result.attempts = [
            TacticAttempt(
                goal_name=name,
                function=function,
                tactic=tactic,
                success=True,
                elapsed_s=elapsed,
            )
        ]
    elif attempts > 0:
        result.attempts = [
            TacticAttempt(
                goal_name=name,
                function=function,
                tactic="refl",
                success=False,
                elapsed_s=0.1,
            )
            for _ in range(attempts)
        ]
    return result


class TestBuildReport:
    """Tests for build_report."""

    def test_all_solved(self):
        results = [
            _make_result("g1", "f1", True, "omega"),
            _make_result("g2", "f2", True, "refl"),
        ]
        report = build_report(Path("test.antt"), results, 2.5)

        assert report.total_goals == 2
        assert report.solved == 2
        assert report.unsolved == 0
        assert report.elapsed_s == 2.5

    def test_mixed_results(self):
        results = [
            _make_result("g1", "f1", True, "omega"),
            _make_result("g2", "f2", False),
        ]
        report = build_report(Path("test.antt"), results, 3.0)

        assert report.total_goals == 2
        assert report.solved == 1
        assert report.unsolved == 1

    def test_solve_rate(self):
        results = [
            _make_result("g1", "f1", True, "omega"),
            _make_result("g2", "f2", True, "refl"),
            _make_result("g3", "f3", False),
        ]
        report = build_report(Path("test.antt"), results, 1.0)

        assert report.solve_rate == pytest.approx(2 / 3)
        assert report.solve_pct == "67%"

    def test_empty_results(self):
        report = build_report(Path("test.antt"), [], 0.0)
        assert report.total_goals == 0
        assert report.solve_rate == 0.0


class TestFormatText:
    """Tests for text format output."""

    def test_contains_header(self):
        report = build_report(
            Path("test.antt"),
            [_make_result("g1", "f1", True, "omega")],
            1.0,
        )
        text = format_text(report)
        assert "antt-synth report for test.antt" in text

    def test_contains_summary(self):
        report = build_report(
            Path("test.antt"),
            [_make_result("g1", "f1", True, "omega")],
            1.5,
        )
        text = format_text(report)
        assert "Goals found:" in text
        assert "Goals solved:" in text
        assert "1.5s" in text

    def test_contains_solved_section(self):
        report = build_report(
            Path("test.antt"),
            [_make_result("add_zero", "add_zero", True, "omega")],
            1.0,
        )
        text = format_text(report)
        assert "Solved:" in text
        assert "?add_zero" in text
        assert "omega" in text

    def test_contains_unsolved_section(self):
        report = build_report(
            Path("test.antt"),
            [_make_result("hard_goal", "hard_fn", False, goal_type="complex goal")],
            1.0,
        )
        text = format_text(report)
        assert "Unsolved:" in text
        assert "?hard_goal" in text
        assert "complex goal" in text

    def test_tactic_distribution(self):
        report = build_report(
            Path("test.antt"),
            [
                _make_result("g1", "f1", True, "omega"),
                _make_result("g2", "f2", True, "omega"),
                _make_result("g3", "f3", True, "refl"),
            ],
            1.0,
        )
        text = format_text(report)
        assert "Tactics used:" in text
        assert "omega:" in text


class TestFormatMarkdown:
    """Tests for markdown format output."""

    def test_has_header(self):
        report = build_report(Path("test.antt"), [], 0.0)
        md = format_markdown(report)
        assert md.startswith("# antt-synth report:")

    def test_has_table(self):
        report = build_report(
            Path("test.antt"),
            [_make_result("g1", "f1", True, "omega")],
            1.0,
        )
        md = format_markdown(report)
        assert "| Metric | Value |" in md
        assert "| Goal | Function |" in md


class TestFormatJson:
    """Tests for JSON format output."""

    def test_valid_json(self):
        report = build_report(
            Path("test.antt"),
            [_make_result("g1", "f1", True, "omega")],
            1.0,
        )
        raw = format_json(report)
        data = json.loads(raw)
        assert data["total_goals"] == 1
        assert data["solved"] == 1
        assert data["solve_rate"] == 1.0

    def test_json_results_structure(self):
        report = build_report(
            Path("test.antt"),
            [_make_result("add_zero", "add_zero", True, "omega")],
            1.0,
        )
        data = json.loads(format_json(report))
        result = data["results"][0]
        assert result["goal"]["name"] == "add_zero"
        assert result["solved"] is True
        assert result["tactic"] == "omega"
        assert result["category"] == "arithmetic"

    def test_json_unicode(self):
        """Ensure ≡ and ℕ are preserved in JSON."""
        report = build_report(
            Path("test.antt"),
            [_make_result("g1", "f1", True, "omega", goal_type="n + 0 ≡ n")],
            1.0,
        )
        raw = format_json(report)
        assert "≡" in raw


class TestFormatReport:
    """Tests for the format_report dispatcher."""

    def test_text_format(self):
        report = build_report(Path("test.antt"), [], 0.0)
        assert "antt-synth report" in format_report(report, "text")

    def test_markdown_format(self):
        report = build_report(Path("test.antt"), [], 0.0)
        assert "# antt-synth report:" in format_report(report, "markdown")

    def test_json_format(self):
        report = build_report(Path("test.antt"), [], 0.0)
        data = json.loads(format_report(report, "json"))
        assert "total_goals" in data

    def test_unknown_format_falls_back_to_text(self):
        report = build_report(Path("test.antt"), [], 0.0)
        result = format_report(report, "unknown")
        assert "antt-synth report" in result


# --- Project-level reporting tests ---


def _make_file_results(
    files: list[tuple[str, list[tuple[str, bool, str | None]]]],
) -> list[tuple[Path, list[SynthesisResult]]]:
    """Build file_results tuples for project report testing.

    Args:
        files: List of (filename, [(goal_name, solved, tactic), ...])
    """
    result = []
    for filename, goals in files:
        results = []
        for goal_name, solved, tactic in goals:
            results.append(
                _make_result(goal_name, goal_name, solved, tactic)
            )
        result.append((Path(filename), results))
    return result


class TestBuildProjectReport:
    """Tests for build_project_report."""

    def test_basic_aggregation(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega"), ("g2", True, "refl")]),
            ("b.antt", [("g3", False, None)]),
        ])
        report = build_project_report(Path("/project"), file_results, 5, 3.0)

        assert report.total_files == 5
        assert report.files_with_holes == 2
        assert report.total_goals == 3
        assert report.total_solved == 2
        assert report.total_unsolved == 1
        assert report.elapsed_s == 3.0

    def test_all_solved(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega")]),
            ("b.antt", [("g2", True, "refl")]),
        ])
        report = build_project_report(Path("/project"), file_results, 2, 1.0)

        assert report.total_unsolved == 0
        assert report.solve_rate == 1.0
        assert report.solve_pct == "100%"

    def test_empty_project(self):
        report = build_project_report(Path("/project"), [], 0, 0.0)
        assert report.total_goals == 0
        assert report.total_solved == 0
        assert report.solve_rate == 0.0

    def test_skips_files_with_no_results(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega")]),
        ])
        # Add a file with empty results
        file_results.append((Path("empty.antt"), []))
        report = build_project_report(Path("/project"), file_results, 3, 1.0)
        assert report.files_with_holes == 1  # only a.antt has results

    def test_solve_pct_rounding(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega"), ("g2", True, "refl"), ("g3", False, None)]),
        ])
        report = build_project_report(Path("/project"), file_results, 1, 1.0)
        assert report.solve_pct == "67%"


class TestFormatProjectText:
    """Tests for format_project_text."""

    def test_contains_header(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega")]),
        ])
        report = build_project_report(Path("/project"), file_results, 1, 1.0)
        text = format_project_text(report)
        assert "antt-synth project report: project/" in text

    def test_contains_metrics(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega"), ("g2", False, None)]),
        ])
        report = build_project_report(Path("/project"), file_results, 3, 2.5)
        text = format_project_text(report)
        assert "Files scanned:" in text
        assert "Files w/ holes:" in text
        assert "Total goals:" in text
        assert "Goals solved:" in text
        assert "Goals unsolved:" in text

    def test_per_file_breakdown(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega"), ("g2", True, "refl")]),
            ("b.antt", [("g3", False, None)]),
        ])
        report = build_project_report(Path("/project"), file_results, 2, 1.0)
        text = format_project_text(report)
        assert "Per-file breakdown:" in text
        assert "a.antt" in text
        assert "b.antt" in text
        assert "OK" in text
        assert "PARTIAL" in text

    def test_tactic_distribution(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega"), ("g2", True, "omega")]),
            ("b.antt", [("g3", True, "refl")]),
        ])
        report = build_project_report(Path("/project"), file_results, 2, 1.0)
        text = format_project_text(report)
        assert "Tactics used (project-wide):" in text
        assert "omega:" in text


class TestFormatProjectMarkdown:
    """Tests for format_project_markdown."""

    def test_has_header(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega")]),
        ])
        report = build_project_report(Path("/project"), file_results, 1, 1.0)
        md = format_project_markdown(report)
        assert md.startswith("# antt-synth project report:")

    def test_has_metrics_table(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega")]),
        ])
        report = build_project_report(Path("/project"), file_results, 1, 1.0)
        md = format_project_markdown(report)
        assert "| Metric | Value |" in md
        assert "| Files scanned |" in md

    def test_per_file_table(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega")]),
            ("b.antt", [("g2", False, None)]),
        ])
        report = build_project_report(Path("/project"), file_results, 2, 1.0)
        md = format_project_markdown(report)
        assert "## Per-file breakdown" in md
        assert "| File | Solved | Total | Rate | Status |" in md
        assert "`a.antt`" in md
        assert "`b.antt`" in md


class TestFormatProjectJson:
    """Tests for format_project_json."""

    def test_valid_json(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega")]),
        ])
        report = build_project_report(Path("/project"), file_results, 1, 1.0)
        raw = format_project_json(report)
        data = json.loads(raw)
        assert data["total_goals"] == 1
        assert data["total_solved"] == 1
        assert data["total_unsolved"] == 0
        assert data["solve_rate"] == 1.0

    def test_files_array(self):
        file_results = _make_file_results([
            ("a.antt", [("g1", True, "omega"), ("g2", True, "refl")]),
            ("b.antt", [("g3", False, None)]),
        ])
        report = build_project_report(Path("/project"), file_results, 2, 1.0)
        data = json.loads(format_project_json(report))
        assert len(data["files"]) == 2
        assert data["files"][0]["name"] == "a.antt"
        assert data["files"][0]["solved"] == 2
        assert data["files"][1]["name"] == "b.antt"
        assert data["files"][1]["solved"] == 0

    def test_per_file_results(self):
        file_results = _make_file_results([
            ("a.antt", [("add_zero", True, "omega")]),
        ])
        report = build_project_report(Path("/project"), file_results, 1, 1.0)
        data = json.loads(format_project_json(report))
        result = data["files"][0]["results"][0]
        assert result["goal"] == "add_zero"
        assert result["solved"] is True
        assert result["tactic"] == "omega"


class TestFormatProjectReport:
    """Tests for the format_project_report dispatcher."""

    def test_text_format(self):
        report = build_project_report(Path("/p"), [], 0, 0.0)
        assert "antt-synth project report" in format_project_report(report, "text")

    def test_markdown_format(self):
        report = build_project_report(Path("/p"), [], 0, 0.0)
        assert "# antt-synth project report:" in format_project_report(report, "markdown")

    def test_json_format(self):
        report = build_project_report(Path("/p"), [], 0, 0.0)
        data = json.loads(format_project_report(report, "json"))
        assert "total_goals" in data

    def test_unknown_format_falls_back_to_text(self):
        report = build_project_report(Path("/p"), [], 0, 0.0)
        result = format_project_report(report, "whatever")
        assert "antt-synth project report" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
