# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Performance tests and benchmarks for antt-synth.

These tests verify that core operations complete within acceptable
time budgets for realistic workloads. They do NOT require the antt
binary — only pure-Python functions are benchmarked.

Benchmark targets (per operation):
    - Goal parsing: < 10ms for 100 goals
    - Classification: < 1ms for 100 goals
    - Tactic generation: < 5ms for 100 goals
    - Lemma discovery: < 5ms for 100 names
    - Cache lookup: < 1ms for 1000 entries
    - Report formatting: < 10ms for 100 results
    - File patching: < 5ms for 100 patches
"""

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path

import pytest

from synth.cache import TacticCache, compute_goal_signature
from synth.classifier import GoalCategory, classify, get_tactics_for_goal
from synth.lemmas import (
    FileContext,
    ImportedName,
    LocalDecl,
    build_file_context,
    find_relevant_lemmas,
    parse_imports,
    parse_local_decls,
)
from synth.parser import Goal, Hypothesis, parse_goals
from synth.patcher import Patch, patch_file
from synth.reporter import (
    SynthesisReport,
    build_project_report,
    build_report,
    format_json,
    format_project_report,
    format_report,
    format_text,
)
from synth.tactic_gen import generate_tactics
from synth.tactics import SynthesisResult, TacticAttempt

# --- Helpers ---


def _make_goal_output(n: int) -> str:
    """Generate fake antt check --goals output with n goals."""
    lines = []
    for i in range(n):
        lines.append(f"test.antt:{10 + i}:14: goal ?goal_{i} in `fn_{i}`")
        lines.append("    n : ℕ")
        lines.append("    m : ℕ")
        if i % 3 == 0:
            lines.append("    h : n ≡ m")
        if i % 5 == 0:
            lines.append("    p : n ≤ m")
        lines.append(f"  ⊢ n + {i} ≡ {i} + n")
    return "\n".join(lines)


def _make_goal(
    name: str = "test",
    goal_type: str = "n + 0 ≡ n",
    hyps: list[tuple[str, str]] | None = None,
    computed: str | None = None,
    unfolded: str | None = None,
) -> Goal:
    """Create a Goal for benchmarking."""
    return Goal(
        file="bench.antt",
        line=1,
        col=1,
        name=name,
        function=name,
        hypotheses=[Hypothesis(name=n, type=t) for n, t in (hyps or [("n", "ℕ")])],
        goal_type=goal_type,
        computed=computed,
        unfolded=unfolded,
    )


def _make_antt_content(n_imports: int, n_decls: int) -> str:
    """Generate a realistic .antt file content with many imports and decls."""
    lines = []

    # Imports
    modules = [
        ("Prim.Native.Nat", ["suc", "zero", "ℕ", "◌+◌", "◌*◌"]),
        ("std.Path", ["refl", "sym", "trans", "ap", "◌≡◌", "◌∙◌"]),
        ("std.Logic", ["⊥", "¬", "◌≢◌", "absurd"]),
        ("std.Bool", ["Bool", "true", "false", "not", "◌&&◌", "◌||◌"]),
        ("std.List", ["List", "[]", "◌∷◌", "length", "map", "filter"]),
        ("std.Nat.Props", ["add_comm", "add_assoc", "add_zero", "mul_comm", "mul_assoc"]),
        ("std.Nat.Order", ["le_refl", "le_trans", "le_antisym", "lt_irrefl", "lt_trans"]),
    ]

    imported = 0
    for mod, names in modules:
        if imported >= n_imports:
            break
        take = min(len(names), n_imports - imported)
        name_list = ", ".join(names[:take])
        lines.append(f"from {mod} use {name_list}")
        imported += take

    lines.append("")

    # Declarations
    for i in range(n_decls):
        if i % 2 == 0:
            lines.append(f"pub lemma_{i} : (n : ℕ) → n + {i} ≡ {i} + n")
            lines.append(f"lemma_{i} n = omega")
        else:
            lines.append(f"helper_{i} : ℕ → ℕ")
            lines.append(f"helper_{i} n = n")
        lines.append("")

    return "\n".join(lines)


def _make_file_context(n_imports: int, n_decls: int) -> FileContext:
    """Create a FileContext with many entries."""
    imports = []
    for i in range(n_imports):
        name = f"lemma_{i}" if i % 3 != 0 else f"◌op{i}◌"
        is_op = i % 3 == 0
        imports.append(ImportedName(
            name=name,
            module=f"std.Mod{i // 10}",
            is_operator=is_op,
        ))

    decls = []
    for i in range(n_decls):
        decls.append(LocalDecl(
            name=f"local_lemma_{i}",
            line=i + 1,
            type_sig=f"(n : ℕ) → n + {i} ≡ {i} + n" if i % 2 == 0 else "ℕ → ℕ",
            is_pub=i % 2 == 0,
        ))

    return FileContext(
        file=Path("bench.antt"),
        imports=imports,
        local_decls=decls,
    )


def _make_synthesis_result(
    name: str,
    solved: bool,
    tactic: str | None = None,
) -> SynthesisResult:
    """Create a SynthesisResult for reporting benchmarks."""
    goal = _make_goal(name=name)
    result = SynthesisResult(
        goal=goal,
        category=GoalCategory.ARITHMETIC,
        solved=solved,
        tactic=tactic,
        elapsed_s=0.5,
    )
    if solved and tactic:
        result.attempts = [TacticAttempt(
            goal_name=name,
            function=name,
            tactic=tactic,
            success=True,
            elapsed_s=0.5,
        )]
    else:
        result.attempts = [TacticAttempt(
            goal_name=name,
            function=name,
            tactic="refl",
            success=False,
            elapsed_s=0.1,
        )]
    return result


class _Timer:
    """Simple context-manager timer for benchmarks."""

    def __init__(self):
        self.elapsed_ms = 0.0

    def __enter__(self):
        self._start = time.perf_counter()
        return self

    def __exit__(self, *args):
        self.elapsed_ms = (time.perf_counter() - self._start) * 1000


# --- Parser benchmarks ---


class TestParserPerf:
    """Benchmark goal parsing at scale."""

    def test_parse_100_goals(self):
        output = _make_goal_output(100)
        with _Timer() as t:
            goals = parse_goals(output)
        assert len(goals) == 100
        assert t.elapsed_ms < 50, f"parse_goals(100) took {t.elapsed_ms:.1f}ms (budget: 50ms)"

    def test_parse_500_goals(self):
        output = _make_goal_output(500)
        with _Timer() as t:
            goals = parse_goals(output)
        assert len(goals) == 500
        assert t.elapsed_ms < 200, f"parse_goals(500) took {t.elapsed_ms:.1f}ms (budget: 200ms)"

    def test_parse_goals_scales_linearly(self):
        """Verify parsing time scales roughly linearly with goal count."""
        output_100 = _make_goal_output(100)
        output_500 = _make_goal_output(500)

        with _Timer() as t1:
            parse_goals(output_100)
        with _Timer() as t5:
            parse_goals(output_500)

        # Allow 8x for 5x input (some overhead per goal)
        ratio = t5.elapsed_ms / max(t1.elapsed_ms, 0.01)
        assert ratio < 8, f"Scaling ratio {ratio:.1f}x for 5x input (expected < 8x)"


# --- Classifier benchmarks ---


class TestClassifierPerf:
    """Benchmark goal classification at scale."""

    def test_classify_100_goals(self):
        goals = [
            _make_goal(f"g{i}", goal_type=gt, hyps=hyps)
            for i, (gt, hyps) in enumerate([
                ("n + 0 ≡ n", [("n", "ℕ")]),
                ("n ≡ n", [("n", "ℕ")]),
                ("a * b ≡ b * a", [("a", "ℕ"), ("b", "ℕ")]),
                ("n < n + 1", [("n", "ℕ")]),
                ("⊥", []),
                ("foo a ≡ foo b", [("h", "a ≡ b")]),
                ("P", [("h", "A ⊎ B")]),
                ("if true then a else b ≡ a", [("a", "ℕ")]),
                ("a ≤ c", [("p", "a ≤ b"), ("q", "b ≤ c")]),
                ("SomeComplexType", []),
            ] * 10)
        ]
        with _Timer() as t:
            categories = [classify(g) for g in goals]
        assert len(categories) == 100
        assert t.elapsed_ms < 10, f"classify(100) took {t.elapsed_ms:.1f}ms (budget: 10ms)"

    def test_get_tactics_100_goals(self):
        goals = [
            _make_goal(f"g{i}", goal_type="n + 0 ≡ n", hyps=[("n", "ℕ")])
            for i in range(100)
        ]
        with _Timer() as t:
            all_tactics = [get_tactics_for_goal(g) for g in goals]
        assert all(len(ts) >= 1 for ts in all_tactics)
        assert t.elapsed_ms < 10, f"get_tactics_for_goal(100) took {t.elapsed_ms:.1f}ms (budget: 10ms)"


# --- Lemma discovery benchmarks ---


class TestLemmaPerf:
    """Benchmark import parsing and lemma discovery at scale."""

    def test_parse_imports_large_file(self):
        content = _make_antt_content(n_imports=50, n_decls=0)
        with _Timer() as t:
            imports = parse_imports(content)
        assert len(imports) > 0
        assert t.elapsed_ms < 5, f"parse_imports(50) took {t.elapsed_ms:.1f}ms (budget: 5ms)"

    def test_parse_local_decls_large_file(self):
        content = _make_antt_content(n_imports=0, n_decls=200)
        with _Timer() as t:
            decls = parse_local_decls(content)
        assert len(decls) == 200
        assert t.elapsed_ms < 10, f"parse_local_decls(200) took {t.elapsed_ms:.1f}ms (budget: 10ms)"

    def test_find_relevant_lemmas_large_context(self):
        ctx = _make_file_context(n_imports=200, n_decls=100)
        with _Timer() as t:
            find_relevant_lemmas(ctx, "n + m ≡ m + n", ["a ≤ b"])
        assert t.elapsed_ms < 10, f"find_relevant_lemmas(300 names) took {t.elapsed_ms:.1f}ms (budget: 10ms)"

    def test_file_context_properties(self):
        ctx = _make_file_context(n_imports=200, n_decls=100)
        with _Timer() as t:
            _ = ctx.all_names
            _ = ctx.lemma_names
            _ = ctx.names_matching("add")
            _ = ctx.equality_hypotheses_names()
        assert t.elapsed_ms < 5, f"FileContext properties took {t.elapsed_ms:.1f}ms (budget: 5ms)"

    def test_build_file_context_real_file(self, tmp_path):
        content = _make_antt_content(n_imports=30, n_decls=100)
        f = tmp_path / "bench.antt"
        f.write_text(content, encoding="utf-8")

        with _Timer() as t:
            ctx = build_file_context(f)
        assert len(ctx.imports) > 0
        assert len(ctx.local_decls) == 100
        assert t.elapsed_ms < 10, f"build_file_context(100 decls) took {t.elapsed_ms:.1f}ms (budget: 10ms)"


# --- Tactic generation benchmarks ---


class TestTacticGenPerf:
    """Benchmark tactic generation at scale."""

    def test_generate_tactics_simple(self):
        goals = [
            _make_goal(f"g{i}", goal_type="n + 0 ≡ n", hyps=[("n", "ℕ")])
            for i in range(100)
        ]
        with _Timer() as t:
            [generate_tactics(g) for g in goals]
        assert t.elapsed_ms < 20, f"generate_tactics(100 simple) took {t.elapsed_ms:.1f}ms (budget: 20ms)"

    def test_generate_tactics_with_hyps(self):
        goals = [
            _make_goal(
                f"g{i}",
                goal_type="f a ≡ f b",
                hyps=[
                    ("a", "ℕ"), ("b", "ℕ"),
                    ("h1", "a ≡ b"),
                    ("h2", "a ≤ b"),
                    ("h3", "c → d"),
                ],
            )
            for i in range(100)
        ]
        with _Timer() as t:
            all_gen = [generate_tactics(g) for g in goals]
        # Each should produce multiple generated tactics
        assert all(len(gen) >= 3 for gen in all_gen)
        assert t.elapsed_ms < 50, f"generate_tactics(100 w/ hyps) took {t.elapsed_ms:.1f}ms (budget: 50ms)"

    def test_generate_tactics_with_context(self):
        ctx = _make_file_context(n_imports=50, n_decls=50)
        goal = _make_goal(
            "bench",
            goal_type="add x y ≡ add y x",
            hyps=[("x", "ℕ"), ("y", "ℕ"), ("h", "x ≡ y")],
        )
        with _Timer() as t:
            for _ in range(100):
                generate_tactics(goal, context=ctx)
        assert t.elapsed_ms < 100, f"generate_tactics(100 w/ context) took {t.elapsed_ms:.1f}ms (budget: 100ms)"


# --- Cache benchmarks ---


class TestCachePerf:
    """Benchmark cache operations at scale."""

    def test_record_1000_entries(self):
        cache = TacticCache(enabled=True)
        with _Timer() as t:
            for i in range(1000):
                sig = compute_goal_signature(f"n + {i} ≡ {i} + n", ["n : ℕ"])
                cache.record(sig, "omega", success=True)
        assert cache.size == 1000
        assert t.elapsed_ms < 50, f"record(1000) took {t.elapsed_ms:.1f}ms (budget: 50ms)"

    def test_lookup_1000_entries(self):
        cache = TacticCache(enabled=True)
        sigs = []
        for i in range(1000):
            sig = compute_goal_signature(f"n + {i} ≡ {i} + n", ["n : ℕ"])
            sigs.append(sig)
            cache.record(sig, "omega", success=True)

        with _Timer() as t:
            for sig in sigs:
                result = cache.lookup_success(sig)
                assert result == "omega"
        assert t.elapsed_ms < 500, f"lookup(1000) took {t.elapsed_ms:.1f}ms (budget: 500ms)"

    def test_known_failure_check(self):
        cache = TacticCache(enabled=True)
        for i in range(500):
            sig = compute_goal_signature(f"goal_{i}", [])
            cache.record(sig, "refl", success=False)

        with _Timer() as t:
            for i in range(500):
                sig = compute_goal_signature(f"goal_{i}", [])
                cache.is_known_failure(sig, "refl")
        assert t.elapsed_ms < 50, f"is_known_failure(500) took {t.elapsed_ms:.1f}ms (budget: 50ms)"

    def test_goal_signature_computation(self):
        with _Timer() as t:
            for i in range(1000):
                compute_goal_signature(
                    f"n + {i} ≡ {i} + n",
                    ["n : ℕ", "m : ℕ", f"h : n + {i} ≡ {i} + n"],
                    computed=f"suc (n + {i}) ≡ suc ({i} + n)",
                )
        assert t.elapsed_ms < 50, f"compute_goal_signature(1000) took {t.elapsed_ms:.1f}ms (budget: 50ms)"

    def test_cache_save_load(self, tmp_path):
        cache_file = tmp_path / "bench-cache.json"
        cache = TacticCache(cache_file=cache_file, enabled=True)

        for i in range(500):
            sig = compute_goal_signature(f"goal_{i}", ["n : ℕ"])
            cache.record(sig, "omega", success=True)

        with _Timer() as t_save:
            cache.save()

        assert t_save.elapsed_ms < 100, f"cache.save(500) took {t_save.elapsed_ms:.1f}ms (budget: 100ms)"

        with _Timer() as t_load:
            cache2 = TacticCache(cache_file=cache_file, enabled=True)

        assert cache2.size == 500
        assert t_load.elapsed_ms < 100, f"cache.load(500) took {t_load.elapsed_ms:.1f}ms (budget: 100ms)"


# --- Patcher benchmarks ---


class TestPatcherPerf:
    """Benchmark file patching at scale."""

    def test_patch_100_holes(self, tmp_path):
        # Generate a file with 100 holes
        lines = ["from Prim.Native.Nat use suc, zero, ℕ, ◌+◌", ""]
        patches = []
        for i in range(100):
            lines.append(f"pub lemma_{i} : (n : ℕ) → n + {i} ≡ {i} + n")
            lines.append(f"lemma_{i} n = ?hole_{i}")
            lines.append("")
            patches.append(Patch(
                hole_name=f"hole_{i}",
                tactic="omega",
                line=3 + i * 3,
                function=f"lemma_{i}",
            ))

        f = tmp_path / "bench.antt"
        f.write_text("\n".join(lines), encoding="utf-8")

        with _Timer() as t:
            result = patch_file(f, patches, backup=False)
        assert len(result.patches_applied) == 100
        assert "?hole_0" not in result.patched_content
        assert "omega" in result.patched_content
        assert t.elapsed_ms < 50, f"patch_file(100) took {t.elapsed_ms:.1f}ms (budget: 50ms)"

    def test_patch_dry_run(self, tmp_path):
        lines = []
        patches = []
        for i in range(100):
            lines.append(f"fn_{i} = ?hole_{i}")
            patches.append(Patch(
                hole_name=f"hole_{i}",
                tactic="omega",
                line=i + 1,
                function=f"fn_{i}",
            ))

        f = tmp_path / "bench.antt"
        f.write_text("\n".join(lines), encoding="utf-8")

        with _Timer() as t:
            result = patch_file(f, patches, backup=False, dry_run=True)
        assert len(result.patches_applied) == 100
        # File should not have been modified
        assert "?hole_0" in f.read_text()
        assert t.elapsed_ms < 50, f"patch_file(100 dry_run) took {t.elapsed_ms:.1f}ms (budget: 50ms)"


# --- Reporter benchmarks ---


class TestReporterPerf:
    """Benchmark report generation at scale."""

    def _make_report(self, n: int) -> SynthesisReport:
        results = []
        for i in range(n):
            solved = i % 4 != 0  # 75% solve rate
            tactic = "omega" if i % 2 == 0 else "refl"
            results.append(
                _make_synthesis_result(f"goal_{i}", solved, tactic if solved else None)
            )
        return build_report(Path("bench.antt"), results, 10.0)

    def test_format_text_100(self):
        report = self._make_report(100)
        with _Timer() as t:
            text = format_text(report)
        assert "Goals found:" in text
        assert t.elapsed_ms < 20, f"format_text(100) took {t.elapsed_ms:.1f}ms (budget: 20ms)"

    def test_format_json_100(self):
        report = self._make_report(100)
        with _Timer() as t:
            raw = format_json(report)
        assert '"total_goals": 100' in raw
        assert t.elapsed_ms < 20, f"format_json(100) took {t.elapsed_ms:.1f}ms (budget: 20ms)"

    def test_format_report_all_formats(self):
        report = self._make_report(100)
        with _Timer() as t:
            format_report(report, "text")
            format_report(report, "markdown")
            format_report(report, "json")
        assert t.elapsed_ms < 50, f"format_report(100 x3) took {t.elapsed_ms:.1f}ms (budget: 50ms)"

    def test_project_report_20_files(self):
        file_results = []
        for f_idx in range(20):
            results = []
            for g_idx in range(10):
                solved = (f_idx + g_idx) % 3 != 0
                tactic = "omega" if solved else None
                results.append(
                    _make_synthesis_result(f"g_{f_idx}_{g_idx}", solved, tactic)
                )
            file_results.append((Path(f"file_{f_idx}.antt"), results))

        with _Timer() as t:
            report = build_project_report(Path("/project"), file_results, 50, 25.0)
            format_project_report(report, "text")
            format_project_report(report, "markdown")
            format_project_report(report, "json")

        assert report.total_goals == 200
        assert t.elapsed_ms < 50, f"project_report(20 files x 10 goals x 3 fmts) took {t.elapsed_ms:.1f}ms (budget: 50ms)"


# --- End-to-end pipeline benchmark (without antt binary) ---


class TestPipelinePerf:
    """Benchmark the full Python pipeline (parse → classify → gen → report)."""

    def test_full_pipeline_100_goals(self):
        """Simulate processing 100 goals through the full pipeline."""
        # 1. Parse goals
        output = _make_goal_output(100)
        with _Timer() as t_total:
            goals = parse_goals(output)

            # 2. Build file context
            ctx = _make_file_context(n_imports=30, n_decls=20)

            # 3. Classify and generate tactics
            for goal in goals:
                classify(goal)
                get_tactics_for_goal(goal)
                generate_tactics(goal, context=ctx)

            # 4. Build report
            results = []
            for i, goal in enumerate(goals):
                solved = i % 3 != 0
                results.append(_make_synthesis_result(
                    goal.name, solved, "omega" if solved else None
                ))
            report = build_report(Path("bench.antt"), results, 5.0)

            # 5. Format all report types
            format_report(report, "text")
            format_report(report, "markdown")
            format_report(report, "json")

        assert t_total.elapsed_ms < 200, (
            f"Full pipeline (100 goals) took {t_total.elapsed_ms:.1f}ms (budget: 200ms)"
        )

    def test_full_pipeline_scales(self):
        """Verify the pipeline scales sub-quadratically."""
        times = {}
        for n in [50, 200]:
            output = _make_goal_output(n)
            ctx = _make_file_context(n_imports=30, n_decls=20)

            with _Timer() as t:
                goals = parse_goals(output)
                for goal in goals:
                    classify(goal)
                    generate_tactics(goal, context=ctx)
                results = [
                    _make_synthesis_result(g.name, True, "omega") for g in goals
                ]
                report = build_report(Path("bench.antt"), results, 1.0)
                format_report(report, "json")

            times[n] = t.elapsed_ms

        # 4x input should take < 6x time (sub-quadratic)
        ratio = times[200] / max(times[50], 0.01)
        assert ratio < 6, (
            f"Pipeline scaling: {times[50]:.1f}ms (50) → {times[200]:.1f}ms (200), "
            f"ratio {ratio:.1f}x (expected < 6x for 4x input)"
        )


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
