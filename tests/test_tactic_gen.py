# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the parametric tactic generator."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path

from synth.lemmas import FileContext, ImportedName, LocalDecl
from synth.parser import Goal, Hypothesis
from synth.tactic_gen import (
    GeneratedTactic,
    _find_equality_hypotheses,
    _generate_cc_tactics,
    _generate_first_of,
    _generate_grind_with_hyps,
    _generate_grw_tactics,
    _generate_rw_tactics,
    generate_tactics,
)


def _make_goal(
    goal_type: str,
    hypotheses: list[tuple[str, str]] | None = None,
    computed: str | None = None,
    name: str = "test",
    function: str = "test_fn",
) -> Goal:
    """Helper to create a Goal for testing."""
    hyps = [Hypothesis(name=n, type=t) for n, t in (hypotheses or [])]
    return Goal(
        file="test.antt",
        line=1,
        col=1,
        name=name,
        function=function,
        hypotheses=hyps,
        goal_type=goal_type,
        computed=computed,
    )


# --- _find_equality_hypotheses ---

class TestFindEqualityHypotheses:
    def test_finds_equality(self):
        g = _make_goal("suc n ≡ suc m", hypotheses=[("h", "n ≡ m")])
        result = _find_equality_hypotheses(g)
        assert len(result) == 1
        assert result[0] == ("h", "n", "m")

    def test_multiple_equalities(self):
        g = _make_goal(
            "f a c ≡ f b d",
            hypotheses=[("h1", "a ≡ b"), ("h2", "c ≡ d"), ("x", "ℕ")],
        )
        result = _find_equality_hypotheses(g)
        assert len(result) == 2
        assert result[0] == ("h1", "a", "b")
        assert result[1] == ("h2", "c", "d")

    def test_no_equalities(self):
        g = _make_goal("n < m", hypotheses=[("n", "ℕ"), ("m", "ℕ")])
        result = _find_equality_hypotheses(g)
        assert result == []


# --- _generate_rw_tactics ---

class TestGenerateRwTactics:
    def test_forward_rewrite(self):
        g = _make_goal("suc n ≡ suc m", hypotheses=[("h", "n ≡ m")])
        result = _generate_rw_tactics(g)
        tactics = [t.tactic for t in result]
        assert "rw h refl" in tactics

    def test_reverse_rewrite(self):
        # Goal mentions m (the RHS of h: n ≡ m)
        g = _make_goal("f m ≡ f n", hypotheses=[("h", "n ≡ m")])
        result = _generate_rw_tactics(g)
        tactics = [t.tactic for t in result]
        assert "rw⁻¹ h refl" in tactics

    def test_multi_rewrite(self):
        g = _make_goal(
            "f a c",
            hypotheses=[("h1", "a ≡ b"), ("h2", "c ≡ d")],
        )
        result = _generate_rw_tactics(g)
        tactics = [t.tactic for t in result]
        # Should generate multi-rewrite
        assert any("rw (h1, h2) refl" in t for t in tactics)

    def test_no_equalities_no_rw(self):
        g = _make_goal("n < m", hypotheses=[("n", "ℕ")])
        result = _generate_rw_tactics(g)
        assert result == []

    def test_priority_forward_higher(self):
        g = _make_goal("n ≡ m", hypotheses=[("h", "n ≡ m")])
        result = _generate_rw_tactics(g)
        fwd = [t for t in result if t.tactic == "rw h refl"]
        rev = [t for t in result if t.tactic == "rw⁻¹ h refl"]
        if fwd and rev:
            assert fwd[0].priority > rev[0].priority


# --- _generate_cc_tactics ---

class TestGenerateCcTactics:
    def test_single_eq_hyp(self):
        g = _make_goal("suc n ≡ suc m", hypotheses=[("h", "n ≡ m")])
        result = _generate_cc_tactics(g)
        tactics = [t.tactic for t in result]
        assert "cc h" in tactics

    def test_multiple_eq_hyps(self):
        g = _make_goal(
            "f a c ≡ f b d",
            hypotheses=[("h1", "a ≡ b"), ("h2", "c ≡ d")],
        )
        result = _generate_cc_tactics(g)
        tactics = [t.tactic for t in result]
        assert "cc h1" in tactics
        assert "cc h2" in tactics
        assert "cc (h1, h2)" in tactics

    def test_no_eq_hyps(self):
        g = _make_goal("n ≡ m", hypotheses=[("n", "ℕ")])
        result = _generate_cc_tactics(g)
        assert result == []


# --- _generate_grind_with_hyps ---

class TestGenerateGrindWithHyps:
    def test_equality_hyp(self):
        g = _make_goal("x ≡ y", hypotheses=[("h", "a ≡ b")])
        result = _generate_grind_with_hyps(g)
        tactics = [t.tactic for t in result]
        assert "grind (h)" in tactics

    def test_ordering_hyp(self):
        g = _make_goal("a ≤ c", hypotheses=[("p", "a ≤ b"), ("q", "b ≤ c")])
        result = _generate_grind_with_hyps(g)
        tactics = [t.tactic for t in result]
        assert "grind (p)" in tactics
        assert "grind (q)" in tactics
        assert "grind (p, q)" in tactics

    def test_no_useful_hyps(self):
        g = _make_goal("n ≡ m", hypotheses=[("n", "ℕ"), ("m", "ℕ")])
        result = _generate_grind_with_hyps(g)
        assert result == []

    def test_arrow_hyp(self):
        g = _make_goal("⊥", hypotheses=[("h", "ℕ → ⊥")])
        result = _generate_grind_with_hyps(g)
        tactics = [t.tactic for t in result]
        assert "grind (h)" in tactics


# --- _generate_grw_tactics ---

class TestGenerateGrwTactics:
    def test_ordering_hyps(self):
        g = _make_goal("a ≤ c", hypotheses=[("p", "a ≤ b")])
        result = _generate_grw_tactics(g)
        tactics = [t.tactic for t in result]
        assert "grw (p)" in tactics

    def test_no_ordering_hyps(self):
        g = _make_goal("n ≡ m", hypotheses=[("h", "n ≡ m")])
        result = _generate_grw_tactics(g)
        assert result == []

    def test_combined_eq_and_ordering(self):
        g = _make_goal(
            "f a ≤ f b",
            hypotheses=[("h", "a ≡ b"), ("p", "a ≤ b")],
        )
        result = _generate_grw_tactics(g)
        tactics = [t.tactic for t in result]
        assert any("h, p" in t or "p" in t for t in tactics)


# --- _generate_first_of ---

class TestGenerateFirstOf:
    def test_with_rw(self):
        g = _make_goal("n ≡ m")
        existing = [
            GeneratedTactic(tactic="rw h refl", base="rw", priority=4.0),
        ]
        result = _generate_first_of(g, existing)
        tactics = [t.tactic for t in result]
        assert "first_of (rw h refl, omega)" in tactics

    def test_with_cc(self):
        g = _make_goal("n ≡ m")
        existing = [
            GeneratedTactic(tactic="cc h", base="cc", priority=2.5),
        ]
        result = _generate_first_of(g, existing)
        tactics = [t.tactic for t in result]
        assert "first_of (cc h, grind)" in tactics

    def test_empty_existing(self):
        g = _make_goal("n ≡ m")
        result = _generate_first_of(g, [])
        assert result == []


# --- generate_tactics (integration) ---

class TestGenerateTactics:
    def test_basic_generation(self):
        g = _make_goal(
            "suc n ≡ suc m",
            hypotheses=[("h", "n ≡ m")],
        )
        result = generate_tactics(g)
        tactics = [t.tactic for t in result]
        assert len(result) > 0
        # Should include rw and cc tactics
        assert any("rw" in t for t in tactics)
        assert any("cc" in t for t in tactics)

    def test_respects_max_generated(self):
        g = _make_goal(
            "f a ≡ f b",
            hypotheses=[("h1", "a ≡ b"), ("h2", "c ≡ d"), ("p", "a ≤ b")],
        )
        result = generate_tactics(g, max_generated=3)
        assert len(result) <= 3

    def test_sorted_by_priority(self):
        g = _make_goal(
            "suc n ≡ suc m",
            hypotheses=[("h", "n ≡ m"), ("p", "a ≤ b")],
        )
        result = generate_tactics(g)
        # Should be sorted by priority descending
        for i in range(len(result) - 1):
            assert result[i].priority >= result[i + 1].priority

    def test_no_duplicates(self):
        g = _make_goal(
            "n ≡ m",
            hypotheses=[("h", "n ≡ m")],
        )
        result = generate_tactics(g)
        tactic_strings = [t.tactic for t in result]
        assert len(tactic_strings) == len(set(tactic_strings))

    def test_with_file_context(self):
        g = _make_goal(
            "a + b ≡ b + a",
            hypotheses=[("a", "ℕ"), ("b", "ℕ")],
        )
        ctx = FileContext(
            file=Path("test.antt"),
            imports=[
                ImportedName(name="add_comm", module="std.Nat"),
            ],
            local_decls=[],
        )
        result = generate_tactics(g, context=ctx)
        tactics = [t.tactic for t in result]
        # Should generate grind with add_comm lemma hint
        assert any("add_comm" in t for t in tactics)

    def test_simp_with_local_defs(self):
        g = _make_goal(
            "my_fn a ≡ my_fn b",
            hypotheses=[("a", "ℕ"), ("b", "ℕ")],
            function="test_fn",
        )
        ctx = FileContext(
            file=Path("test.antt"),
            imports=[],
            local_decls=[
                LocalDecl(name="my_fn", line=1, type_sig="ℕ → ℕ", is_pub=True),
            ],
        )
        result = generate_tactics(g, context=ctx)
        tactics = [t.tactic for t in result]
        assert any("simp (my_fn)" in t for t in tactics)

    def test_no_hyps_no_crash(self):
        g = _make_goal("SomeComplexType")
        result = generate_tactics(g)
        # Should not crash, may produce empty list
        assert isinstance(result, list)


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
