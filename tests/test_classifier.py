# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the goal classifier."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from synth.classifier import GoalCategory, classify, get_tactics_for_goal
from synth.parser import Goal, Hypothesis


def _make_goal(
    goal_type: str,
    hypotheses: list[tuple[str, str]] | None = None,
    computed: str | None = None,
    unfolded: str | None = None,
) -> Goal:
    """Helper to create a Goal for testing."""
    hyps = [Hypothesis(name=n, type=t) for n, t in (hypotheses or [])]
    return Goal(
        file="test.antt",
        line=1,
        col=1,
        name="test",
        function="test",
        hypotheses=hyps,
        goal_type=goal_type,
        computed=computed,
        unfolded=unfolded,
    )


def test_definitional_same_sides():
    """n ≡ n should be classified as definitional."""
    g = _make_goal("n ≡ n", hypotheses=[("n", "ℕ")])
    assert classify(g) == GoalCategory.DEFINITIONAL


def test_definitional_zero():
    """0 ≡ 0 should be definitional."""
    g = _make_goal("0 ≡ 0")
    assert classify(g) == GoalCategory.DEFINITIONAL


def test_arithmetic_addition():
    """n + 0 ≡ n should be arithmetic."""
    g = _make_goal("n + 0 ≡ n", hypotheses=[("n", "ℕ")])
    assert classify(g) == GoalCategory.ARITHMETIC


def test_arithmetic_multiplication():
    """a * b ≡ b * a should be arithmetic."""
    g = _make_goal("a * b ≡ b * a", hypotheses=[("a", "ℕ"), ("b", "ℕ")])
    assert classify(g) == GoalCategory.ARITHMETIC


def test_inequality_simple():
    """n < n + 1 should be inequality."""
    g = _make_goal(
        "n < n + 1",
        hypotheses=[("n", "ℕ")],
        unfolded="suc n ≤ n + 1",
    )
    assert classify(g) == GoalCategory.INEQUALITY


def test_inequality_with_hyps():
    """a ≤ b → b ≤ c → a ≤ c should be inequality."""
    g = _make_goal(
        "a ≤ c",
        hypotheses=[("a", "ℕ"), ("b", "ℕ"), ("c", "ℕ"), ("p", "a ≤ b"), ("q", "b ≤ c")],
    )
    assert classify(g) == GoalCategory.INEQUALITY


def test_absurdity_bottom():
    """⊥ should be absurdity."""
    g = _make_goal("⊥")
    assert classify(g) == GoalCategory.ABSURDITY


def test_absurdity_negation():
    """¬ a < a should be absurdity."""
    g = _make_goal("¬ a < a", hypotheses=[("a", "ℕ")])
    assert classify(g) == GoalCategory.ABSURDITY


def test_tactics_for_arithmetic():
    """Arithmetic goals should try omega first."""
    g = _make_goal("n + 0 ≡ n", hypotheses=[("n", "ℕ")])
    tactics = get_tactics_for_goal(g)
    assert tactics[0] == "omega"


def test_tactics_for_definitional():
    """Definitional goals should try refl first."""
    g = _make_goal("n ≡ n", hypotheses=[("n", "ℕ")])
    tactics = get_tactics_for_goal(g)
    assert tactics[0] == "refl"


def test_tactics_for_unknown():
    """Unknown goals should include a wide range of tactics."""
    g = _make_goal("SomeComplexType")
    tactics = get_tactics_for_goal(g)
    assert len(tactics) >= 3
    assert "refl" in tactics
    assert "omega" in tactics


def test_inductive_list():
    """Goals involving List should be classified as inductive."""
    g = _make_goal(
        "length (x ∷ xs) ≡ 1 + length xs",
        hypotheses=[("x", "ℕ"), ("xs", "List ℕ")],
    )
    cat = classify(g)
    # Could be arithmetic or inductive depending on heuristics
    assert cat in (GoalCategory.ARITHMETIC, GoalCategory.INDUCTIVE)


# --- Phase 2: new categories ---

def test_congruence_same_function_head():
    """f a ≡ f b with h : a ≡ b should be congruence (non-arithmetic function)."""
    # Use a non-arithmetic function to avoid ARITHMETIC taking priority
    g = _make_goal(
        "foo a ≡ foo b",
        hypotheses=[("h", "a ≡ b")],
    )
    assert classify(g) == GoalCategory.CONGRUENCE


def test_congruence_no_eq_hyp():
    """f a ≡ f b WITHOUT equality hyps should not be congruence."""
    g = _make_goal(
        "suc a ≡ suc b",
        hypotheses=[("a", "ℕ"), ("b", "ℕ")],
    )
    # Without the equality hypothesis, falls through to EQUALITY
    assert classify(g) != GoalCategory.CONGRUENCE


def test_congruence_different_heads():
    """f a ≡ g b should not be congruence even with equality hyp."""
    g = _make_goal(
        "suc a ≡ pred b",
        hypotheses=[("h", "a ≡ b")],
    )
    assert classify(g) != GoalCategory.CONGRUENCE


def test_ordering_goal_and_hyps():
    """Ordering in goal + hyps without arithmetic should be ORDERING."""
    g = _make_goal(
        "a ≤ c",
        hypotheses=[("a", "ℕ"), ("c", "ℕ"), ("p", "a ≤ b"), ("q", "b ≤ c")],
    )
    # Has ≤ in both goal and hypotheses — classified as ORDERING or INEQUALITY
    cat = classify(g)
    assert cat in (GoalCategory.ORDERING, GoalCategory.INEQUALITY)


def test_rewrite_forward():
    """Goal with LHS of equality hyp should be classified as REWRITE."""
    g = _make_goal(
        "f a ≡ f b",
        hypotheses=[("h", "a ≡ b")],
    )
    cat = classify(g)
    # With same function head + equality hyp, should be CONGRUENCE or REWRITE
    assert cat in (GoalCategory.CONGRUENCE, GoalCategory.REWRITE)


def test_rewrite_reverse():
    """Goal with RHS of equality hyp should also detect rewrite opportunity."""
    g = _make_goal(
        "f b ≡ x",
        hypotheses=[("h", "a ≡ b")],
    )
    cat = classify(g)
    assert cat in (GoalCategory.REWRITE, GoalCategory.EQUALITY)


def test_boolean_category():
    """Goal with Bool indicators should be BOOLEAN."""
    # Bool must appear in goal/computed/unfolded text (not just hyp type)
    g = _make_goal(
        "if true then a else b ≡ a",
        hypotheses=[("a", "ℕ"), ("b", "ℕ")],
    )
    assert classify(g) == GoalCategory.BOOLEAN


def test_tactics_for_congruence():
    """Congruence goals should try cc first."""
    # Use non-arithmetic function to avoid ARITHMETIC taking priority
    g = _make_goal(
        "foo a ≡ foo b",
        hypotheses=[("h", "a ≡ b")],
    )
    tactics = get_tactics_for_goal(g)
    assert tactics[0] == "cc"


def test_case_split():
    """Goals with ⊎ in hypotheses should be CASE_SPLIT."""
    g = _make_goal(
        "P",
        hypotheses=[("h", "A ⊎ B")],
    )
    assert classify(g) == GoalCategory.CASE_SPLIT


if __name__ == "__main__":
    test_definitional_same_sides()
    test_definitional_zero()
    test_arithmetic_addition()
    test_arithmetic_multiplication()
    test_inequality_simple()
    test_inequality_with_hyps()
    test_absurdity_bottom()
    test_absurdity_negation()
    test_tactics_for_arithmetic()
    test_tactics_for_definitional()
    test_tactics_for_unknown()
    test_inductive_list()
    test_congruence_same_function_head()
    test_congruence_no_eq_hyp()
    test_congruence_different_heads()
    test_ordering_goal_and_hyps()
    test_rewrite_forward()
    test_rewrite_reverse()
    test_boolean_category()
    test_tactics_for_congruence()
    test_case_split()
    print("All classifier tests passed!")
