# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the tactic synthesis engine (tactics.py).

All tests mock the antt binary via monkeypatching check_tactic_sync/async
so no actual subprocess is needed.
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path
from unittest.mock import patch

import pytest

from synth.cache import TacticCache
from synth.classifier import GoalCategory
from synth.parser import Goal, Hypothesis
from synth.tactics import (
    SynthesisResult,
    TacticAttempt,
    TacticConfig,
    _get_ordered_tactics,
    _goal_signature,
    _patch_content,
    synthesize_all_async,
    synthesize_all_sync,
    synthesize_goal_sync,
)

# --- Helpers ---


def _make_goal(
    name: str = "test_hole",
    function: str = "test_fn",
    goal_type: str = "n + 0 ≡ n",
    hyps: list[tuple[str, str]] | None = None,
) -> Goal:
    return Goal(
        file="test.antt",
        line=10,
        col=14,
        name=name,
        function=function,
        hypotheses=[Hypothesis(name=n, type=t) for n, t in (hyps or [("n", "ℕ")])],
        goal_type=goal_type,
    )


def _make_antt_file(tmp_path: Path, name: str = "test.antt") -> Path:
    """Create a minimal .antt file with a hole."""
    f = tmp_path / name
    f.write_text(
        "from Prim.Native.Nat use suc, zero, ℕ, ◌+◌\n"
        "from std.Path use refl, ◌≡◌\n\n"
        "pub test_fn : (n : ℕ) → n + 0 ≡ n\n"
        "test_fn n = ?test_hole\n",
        encoding="utf-8",
    )
    return f


def _make_multi_hole_file(tmp_path: Path) -> Path:
    """Create a file with multiple holes."""
    f = tmp_path / "multi.antt"
    f.write_text(
        "from Prim.Native.Nat use suc, zero, ℕ, ◌+◌\n"
        "from std.Path use refl, ◌≡◌\n\n"
        "pub add_zero : (n : ℕ) → n + 0 ≡ n\n"
        "add_zero n = ?add_zero\n\n"
        "pub zero_add : (n : ℕ) → 0 + n ≡ n\n"
        "zero_add n = ?zero_add\n\n"
        "pub hard : (a b : ℕ) → a + b ≡ b + a\n"
        "hard a b = ?hard\n",
        encoding="utf-8",
    )
    return f


# --- _patch_content tests ---


class TestPatchContent:
    def test_replaces_hole(self):
        content = "test_fn n = ?test_hole\n"
        result = _patch_content(content, "test_hole", "omega")
        assert result == "test_fn n = omega\n"

    def test_does_not_replace_partial_match(self):
        content = "test_fn n = ?test_hole_extra\n"
        result = _patch_content(content, "test_hole", "omega")
        # Should not replace because "test_hole_extra" != "test_hole"
        assert result == "test_fn n = ?test_hole_extra\n"

    def test_replaces_only_first(self):
        content = "a = ?h\nb = ?h\n"
        result = _patch_content(content, "h", "omega")
        assert result == "a = omega\nb = ?h\n"

    def test_no_match_returns_same(self):
        content = "test_fn n = refl\n"
        result = _patch_content(content, "nonexistent", "omega")
        assert result == content


# --- _goal_signature tests ---


class TestGoalSignature:
    def test_produces_string(self):
        goal = _make_goal()
        sig = _goal_signature(goal)
        assert isinstance(sig, str)
        assert len(sig) == 16  # sha256[:16]

    def test_same_goal_same_signature(self):
        g1 = _make_goal()
        g2 = _make_goal()
        assert _goal_signature(g1) == _goal_signature(g2)

    def test_different_goals_different_signatures(self):
        g1 = _make_goal(goal_type="n + 0 ≡ n")
        g2 = _make_goal(goal_type="0 + n ≡ n")
        assert _goal_signature(g1) != _goal_signature(g2)


# --- _get_ordered_tactics tests ---


class TestGetOrderedTactics:
    def test_default_tactics(self):
        goal = _make_goal(goal_type="n + 0 ≡ n")
        config = TacticConfig()
        tactics = _get_ordered_tactics(goal, config)
        assert len(tactics) >= 1
        # Arithmetic goal -> omega first
        assert tactics[0] == "omega"

    def test_respects_enabled_filter(self):
        goal = _make_goal()
        config = TacticConfig(enabled_tactics=["omega", "refl"])
        tactics = _get_ordered_tactics(goal, config)
        for t in tactics:
            # Only bare tactics should be in enabled set;
            # generated tactics (like "rw h refl") are always added
            if " " not in t and "(" not in t:
                assert t in {"omega", "refl"}

    def test_respects_max_tactics(self):
        goal = _make_goal()
        config = TacticConfig(max_tactics=3)
        tactics = _get_ordered_tactics(goal, config)
        assert len(tactics) <= 3

    def test_includes_generated_tactics(self):
        goal = _make_goal(
            goal_type="f a ≡ f b",
            hyps=[("a", "ℕ"), ("b", "ℕ"), ("h", "a ≡ b")],
        )
        config = TacticConfig(use_generated_tactics=True, max_tactics=20)
        tactics = _get_ordered_tactics(goal, config)
        # Should include generated rw/cc tactics
        has_generated = any("rw" in t or "cc" in t for t in tactics if " " in t or "(" in t)
        assert has_generated

    def test_no_generated_when_disabled(self):
        goal = _make_goal(
            goal_type="f a ≡ f b",
            hyps=[("h", "a ≡ b")],
        )
        config = TacticConfig(use_generated_tactics=False, max_tactics=20)
        tactics = _get_ordered_tactics(goal, config)
        # No generated tactics (no spaces or parens in bare tactics)
        for t in tactics:
            assert " " not in t and "(" not in t


# --- synthesize_goal_sync tests (mocked) ---


class TestSynthesizeGoalSync:
    """Tests for synthesize_goal_sync with mocked antt binary."""

    def test_solves_on_first_tactic(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal()

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            result = synthesize_goal_sync(f, goal)

        assert result.solved is True
        assert result.tactic is not None
        assert len(result.attempts) >= 1
        assert result.attempts[0].success is True
        # File should be restored to original
        assert "?test_hole" in f.read_text()

    def test_fails_all_tactics(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal()

        with patch("synth.tactics.check_tactic_sync", return_value=False):
            config = TacticConfig(max_tactics=3, use_generated_tactics=False)
            result = synthesize_goal_sync(f, goal, config)

        assert result.solved is False
        assert result.tactic is None
        assert len(result.attempts) >= 1
        # File should be restored
        assert "?test_hole" in f.read_text()

    def test_solves_on_second_tactic(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal()
        call_count = 0

        def mock_check(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return call_count >= 2  # Fail first, succeed second

        with patch("synth.tactics.check_tactic_sync", side_effect=mock_check):
            config = TacticConfig(max_tactics=5, use_generated_tactics=False)
            result = synthesize_goal_sync(f, goal, config)

        assert result.solved is True
        assert len(result.attempts) == 2
        assert result.attempts[0].success is False
        assert result.attempts[1].success is True

    def test_restores_on_exception(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal()
        original = f.read_text()

        def mock_check(*args, **kwargs):
            raise RuntimeError("simulated antt crash")

        with patch("synth.tactics.check_tactic_sync", side_effect=mock_check):
            config = TacticConfig(max_tactics=2, use_generated_tactics=False)
            result = synthesize_goal_sync(f, goal, config)

        # File must be restored even after exception
        assert f.read_text() == original
        assert result.solved is False
        assert all(a.error is not None for a in result.attempts)

    def test_uses_cache_hit(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal()
        cache = TacticCache(enabled=True)

        # Pre-populate cache
        sig = _goal_signature(goal)
        cache.record(sig, "omega", success=True)

        config = TacticConfig(
            cache=cache,
            max_tactics=5,
            use_generated_tactics=False,
        )

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            result = synthesize_goal_sync(f, goal, config)

        assert result.solved is True
        # omega should be tried first (cache hit promoted it)
        assert result.tactic == "omega"

    def test_skips_cached_failures(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal()
        cache = TacticCache(enabled=True)

        # Pre-populate cache with failure for "refl"
        sig = _goal_signature(goal)
        cache.record(sig, "refl", success=False)

        config = TacticConfig(
            cache=cache,
            max_tactics=5,
            use_generated_tactics=False,
        )

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            result = synthesize_goal_sync(f, goal, config)

        assert result.solved is True
        # Should not have attempted "refl" (cached failure)
        attempted_tactics = [a.tactic for a in result.attempts]
        assert "refl" not in attempted_tactics

    def test_records_category(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal(goal_type="n + 0 ≡ n")

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            result = synthesize_goal_sync(f, goal)

        assert result.category == GoalCategory.ARITHMETIC

    def test_elapsed_time_tracked(self, tmp_path):
        f = _make_antt_file(tmp_path)
        goal = _make_goal()

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            result = synthesize_goal_sync(f, goal)

        assert result.elapsed_s >= 0
        assert all(a.elapsed_s >= 0 for a in result.attempts)


# --- synthesize_all_sync tests (mocked) ---


class TestSynthesizeAllSync:
    """Tests for synthesize_all_sync with mocked antt binary."""

    def test_solves_all_goals(self, tmp_path):
        f = _make_multi_hole_file(tmp_path)
        goals = [
            _make_goal("add_zero", "add_zero", "n + 0 ≡ n"),
            _make_goal("zero_add", "zero_add", "0 + n ≡ n"),
        ]

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            config = TacticConfig(use_generated_tactics=False)
            results = synthesize_all_sync(f, goals, config)

        assert len(results) == 2
        assert all(r.solved for r in results)
        # File should be restored to original
        content = f.read_text()
        assert "?add_zero" in content
        assert "?zero_add" in content

    def test_partial_solve(self, tmp_path):
        f = _make_multi_hole_file(tmp_path)
        goals = [
            _make_goal("add_zero", "add_zero", "n + 0 ≡ n"),
            _make_goal("hard", "hard", "a + b ≡ b + a"),
        ]

        call_count = 0

        def mock_check(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            # First goal succeeds on first try, second always fails
            return call_count == 1

        with patch("synth.tactics.check_tactic_sync", side_effect=mock_check):
            config = TacticConfig(max_tactics=2, use_generated_tactics=False)
            results = synthesize_all_sync(f, goals, config)

        assert len(results) == 2
        assert results[0].solved is True
        assert results[1].solved is False

    def test_empty_goals_list(self, tmp_path):
        f = _make_antt_file(tmp_path)
        results = synthesize_all_sync(f, [])
        assert results == []

    def test_saves_cache_at_end(self, tmp_path):
        f = _make_antt_file(tmp_path)
        cache_file = tmp_path / "test-cache.json"
        cache = TacticCache(cache_file=cache_file, enabled=True)
        goal = _make_goal()

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            config = TacticConfig(cache=cache, use_generated_tactics=False)
            synthesize_all_sync(f, [goal], config)

        # Cache should have been saved
        assert cache_file.exists()
        assert cache.size > 0

    def test_file_restored_after_all(self, tmp_path):
        f = _make_multi_hole_file(tmp_path)
        original = f.read_text()
        goals = [
            _make_goal("add_zero", "add_zero"),
            _make_goal("zero_add", "zero_add"),
        ]

        with patch("synth.tactics.check_tactic_sync", return_value=True):
            config = TacticConfig(use_generated_tactics=False)
            synthesize_all_sync(f, goals, config)

        # Must be restored to original
        assert f.read_text() == original


# --- synthesize_all_async tests (mocked) ---


class TestSynthesizeAllAsync:
    """Tests for synthesize_all_async with mocked antt binary."""

    def test_solves_all_goals(self, tmp_path):
        f = _make_multi_hole_file(tmp_path)
        goals = [
            _make_goal("add_zero", "add_zero"),
            _make_goal("zero_add", "zero_add"),
        ]

        async def mock_check(*args, **kwargs):
            return True

        with patch("synth.tactics.check_tactic_async", side_effect=mock_check):
            config = TacticConfig(use_generated_tactics=False)
            results = asyncio.run(synthesize_all_async(f, goals, config))

        assert len(results) == 2
        assert all(r.solved for r in results)

    def test_file_restored_after_async(self, tmp_path):
        f = _make_multi_hole_file(tmp_path)
        original = f.read_text()
        goals = [_make_goal("add_zero", "add_zero")]

        async def mock_check(*args, **kwargs):
            return True

        with patch("synth.tactics.check_tactic_async", side_effect=mock_check):
            config = TacticConfig(use_generated_tactics=False)
            asyncio.run(synthesize_all_async(f, goals, config))

        assert f.read_text() == original


# --- SynthesisResult tests ---


class TestSynthesisResult:
    def test_to_patch_when_solved(self):
        goal = _make_goal()
        result = SynthesisResult(
            goal=goal,
            category=GoalCategory.ARITHMETIC,
            solved=True,
            tactic="omega",
        )
        p = result.to_patch()
        assert p is not None
        assert p.hole_name == "test_hole"
        assert p.tactic == "omega"
        assert p.line == 10

    def test_to_patch_when_unsolved(self):
        goal = _make_goal()
        result = SynthesisResult(
            goal=goal,
            category=GoalCategory.ARITHMETIC,
            solved=False,
        )
        assert result.to_patch() is None

    def test_num_attempts(self):
        goal = _make_goal()
        result = SynthesisResult(
            goal=goal,
            category=GoalCategory.ARITHMETIC,
            solved=False,
        )
        result.attempts = [
            TacticAttempt(goal_name="g", function="f", tactic="refl", success=False, elapsed_s=0.1),
            TacticAttempt(goal_name="g", function="f", tactic="omega", success=True, elapsed_s=0.2),
        ]
        assert result.num_attempts == 2


# --- Config validation tests (bonus, since we added _validate_config) ---


class TestConfigValidation:
    def test_negative_timeout_clamped(self):
        from synth.config import SynthConfig, _validate_config
        c = SynthConfig(timeout_per_tactic=-5)
        _validate_config(c)
        assert c.timeout_per_tactic == 30.0

    def test_zero_parallel_clamped(self):
        from synth.config import SynthConfig, _validate_config
        c = SynthConfig(max_parallel=0)
        _validate_config(c)
        assert c.max_parallel == 1

    def test_invalid_log_level_clamped(self):
        from synth.config import SynthConfig, _validate_config
        c = SynthConfig(log_level="INVALID")
        _validate_config(c)
        assert c.log_level == "INFO"

    def test_invalid_format_clamped(self):
        from synth.config import SynthConfig, _validate_config
        c = SynthConfig(report_format="xml")
        _validate_config(c)
        assert c.report_format == "text"

    def test_valid_config_unchanged(self):
        from synth.config import SynthConfig, _validate_config
        c = SynthConfig(
            timeout_per_tactic=60.0,
            max_parallel=4,
            log_level="DEBUG",
            report_format="json",
        )
        _validate_config(c)
        assert c.timeout_per_tactic == 60.0
        assert c.max_parallel == 4
        assert c.log_level == "DEBUG"
        assert c.report_format == "json"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
