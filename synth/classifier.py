# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Classify goals by type to determine optimal tactic ordering.

Enhanced in Phase 2 with:
- CONGRUENCE category for f a ≡ f b when a ≡ b is available
- Improved computed-form analysis for definitional detection
- Better heuristics using hypothesis structure
"""

from __future__ import annotations

import re
from enum import Enum, auto
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .parser import Goal


class GoalCategory(Enum):
    """Category of a proof goal, determining which tactics to try first."""

    DEFINITIONAL = auto()  # LHS and RHS are definitionally equal
    ARITHMETIC = auto()  # Linear/polynomial arithmetic over ℕ
    INEQUALITY = auto()  # Ordering goals: a < b, a ≤ b
    BOOLEAN = auto()  # Bool, true, false, if-then-else
    EQUALITY = auto()  # a ≡ b (complex equality)
    CONGRUENCE = auto()  # f a ≡ f b with a ≡ b available
    CASE_SPLIT = auto()  # Requires case analysis on data types
    REWRITE = auto()  # Has hypothesis h : a ≡ b usable for rewriting
    ABSURDITY = auto()  # Goal is ⊥ or hypothesis provides contradiction
    INDUCTIVE = auto()  # Needs induction over lists, nats, etc.
    ORDERING = auto()  # Generalized ordering with ≤, < and hypotheses
    UNKNOWN = auto()  # None of the above


# Tactic priority by category.
# Each category maps to an ordered list of tactics to try.
TACTIC_PRIORITY: dict[GoalCategory, list[str]] = {
    GoalCategory.DEFINITIONAL: ["refl"],
    GoalCategory.ARITHMETIC: ["omega", "refl", "grind"],
    GoalCategory.INEQUALITY: ["omega", "grind"],
    GoalCategory.BOOLEAN: ["grind", "simp", "omega"],
    GoalCategory.EQUALITY: ["refl", "omega", "grind", "cc", "simp"],
    GoalCategory.CONGRUENCE: ["cc", "refl", "omega", "grind"],
    GoalCategory.CASE_SPLIT: ["grind", "omega", "simp"],
    GoalCategory.REWRITE: ["omega", "grind", "cc", "simp"],
    GoalCategory.ABSURDITY: ["omega", "grind"],
    GoalCategory.INDUCTIVE: ["grind", "omega", "simp"],
    GoalCategory.ORDERING: ["omega", "grind", "grw"],
    GoalCategory.UNKNOWN: ["refl", "omega", "grind", "cc", "simp", "search"],
}


# Symbols indicating arithmetic
_ARITH_OPS = re.compile(r"[+*\-/^%]|◌\+◌|◌\*◌|◌\-◌|◌/◌|◌\^◌|◌%◌|suc|pred|min|max")
_NAT_TYPE = re.compile(r"\bℕ\b")
_INEQ_OPS = re.compile(r"[<≤]|◌<◌|◌≤◌")
_EQ_OP = re.compile(r"≡")
_BOOL_INDICATORS = re.compile(r"\b(Bool|true|false|if|then|else)\b")
_ABSURD_INDICATORS = re.compile(r"⊥|absurd|¬|≢")
_LIST_INDICATORS = re.compile(r"\b(List|length|reverse|map|filter|take|drop|∷|\+\+)\b|◌∷◌|◌\+\+◌")


def classify(goal: Goal) -> GoalCategory:
    """Classify a goal to determine which tactics to try first.

    The classification is a heuristic based on the structure of the goal
    type, the computed/unfolded forms, and the hypotheses.

    Args:
        goal: A parsed Goal object.

    Returns:
        The GoalCategory that best describes this goal.
    """
    goal_text = goal.goal_type
    computed = goal.computed or ""
    unfolded = goal.unfolded or ""
    combined = f"{goal_text} {computed} {unfolded}"

    # Check hypotheses for useful context
    hyp_types = [h.type for h in goal.hypotheses]
    hyp_text = " ".join(hyp_types)

    # 1. Definitional equality: computed form shows LHS ≡ RHS are the same
    if _is_definitional(goal):
        return GoalCategory.DEFINITIONAL

    # 2. Absurdity: goal is ⊥ or hypotheses contain contradiction
    if _is_absurdity(goal_text, hyp_text, combined):
        return GoalCategory.ABSURDITY

    # 3. Arithmetic: contains +, *, -, /, ^, % with ℕ
    if _is_arithmetic(combined, hyp_text):
        # Sub-classify: inequality vs equation
        if _INEQ_OPS.search(goal_text) and not _EQ_OP.search(goal_text):
            return GoalCategory.INEQUALITY
        return GoalCategory.ARITHMETIC

    # 4. Boolean
    if _BOOL_INDICATORS.search(combined):
        return GoalCategory.BOOLEAN

    # 5. Congruence: f a ≡ f b with a ≡ b in hypotheses
    if _is_congruence(goal):
        return GoalCategory.CONGRUENCE

    # 6. Rewrite: hypothesis has a ≡ b and goal mentions a
    if _has_rewrite_opportunity(goal):
        return GoalCategory.REWRITE

    # 7. Ordering: goal involves ≤ or < with ordering hypotheses
    if _is_ordering(goal_text, hyp_text):
        return GoalCategory.ORDERING

    # 8. Inductive: involves lists or recursive structures
    if _LIST_INDICATORS.search(combined):
        return GoalCategory.INDUCTIVE

    # 9. Case split: data type constructors in hypotheses
    if _needs_case_split(hyp_text):
        return GoalCategory.CASE_SPLIT

    # 10. Equality: a ≡ b
    if _EQ_OP.search(goal_text):
        return GoalCategory.EQUALITY

    # 11. Unknown
    return GoalCategory.UNKNOWN


def get_tactics_for_goal(goal: Goal) -> list[str]:
    """Return ordered list of tactics to try for a goal.

    Args:
        goal: A parsed Goal object.

    Returns:
        List of tactic names in priority order.
    """
    category = classify(goal)
    return list(TACTIC_PRIORITY[category])


def _is_definitional(goal: Goal) -> bool:
    """Check if the goal is definitionally equal (refl should solve it).

    Heuristics:
    - The computed form shows the same term on both sides of ≡
    - Goal is `n ≡ n` or `0 ≡ 0`
    - Computed form normalizes to identical LHS/RHS
    """
    if goal.computed:
        # If computed form is "X ≡ X" (same both sides)
        m = re.match(r"^◌≡◌ \{A = .+\} (.+) (.+)$", goal.computed)
        if m and m.group(1).strip() == m.group(2).strip():
            return True

    # Direct pattern: X ≡ X
    m = re.match(r"^(.+) ≡ (.+)$", goal.goal_type)
    if m:
        lhs = m.group(1).strip()
        rhs = m.group(2).strip()
        if lhs == rhs:
            return True

    return False


def _is_absurdity(goal_text: str, hyp_text: str, combined: str) -> bool:
    """Check if the goal involves absurdity/contradiction."""
    # Goal is ⊥
    if goal_text.strip() == "⊥":
        return True
    # Goal is ¬ P (which is P → ⊥)
    return bool(goal_text.startswith("¬ ") or "→ ⊥" in goal_text)


def _is_arithmetic(combined: str, hyp_text: str) -> bool:
    """Check if the goal is about arithmetic."""
    has_arith = bool(_ARITH_OPS.search(combined))
    has_nat = bool(_NAT_TYPE.search(combined)) or bool(_NAT_TYPE.search(hyp_text))
    has_ineq = bool(_INEQ_OPS.search(combined))
    has_eq = bool(_EQ_OP.search(combined))

    # Arithmetic if: has arithmetic operations OR (inequalities with ℕ)
    if has_arith and (has_nat or has_ineq or has_eq):
        return True
    return bool(has_ineq and has_nat)


def _is_congruence(goal: Goal) -> bool:
    """Check if the goal is a congruence: f a ≡ f b with a ≡ b available.

    Looks for patterns where the goal has the same function applied to
    different arguments, and hypotheses provide the needed equalities.
    """
    m = re.match(r"^(.+) ≡ (.+)$", goal.goal_type)
    if not m:
        return False

    lhs = m.group(1).strip()
    rhs = m.group(2).strip()

    # Check if LHS and RHS share a common function prefix
    # Pattern: f x ≡ f y  or  f (x) ≡ f (y)
    lhs_parts = lhs.split(None, 1)
    rhs_parts = rhs.split(None, 1)
    if len(lhs_parts) >= 2 and len(rhs_parts) >= 2 and lhs_parts[0] == rhs_parts[0]:
        # Same function head — check if we have equalities between args
        for h in goal.hypotheses:
            if "≡" in h.type:
                return True

    return False


def _has_rewrite_opportunity(goal: Goal) -> bool:
    """Check if a hypothesis provides a rewrite opportunity.

    Enhanced: also checks if RHS appears in goal (for rw⁻¹).
    """
    for h in goal.hypotheses:
        if "≡" in h.type:
            m = re.match(r"(.+) ≡ (.+)", h.type)
            if m:
                lhs = m.group(1).strip()
                rhs = m.group(2).strip()
                # Forward: LHS appears in goal
                if lhs in goal.goal_type:
                    return True
                # Reverse: RHS appears in goal
                if rhs in goal.goal_type:
                    return True
    return False


def _is_ordering(goal_text: str, hyp_text: str) -> bool:
    """Check if the goal is about ordering (non-arithmetic ≤/<).

    Specifically for goals where ordering hypotheses provide the
    main proof content, without arithmetic operations.
    """
    has_ineq_in_goal = bool(_INEQ_OPS.search(goal_text))
    has_ineq_in_hyps = bool(_INEQ_OPS.search(hyp_text))

    # Goal and hypotheses both involve ordering, but no arithmetic
    return bool(has_ineq_in_goal and has_ineq_in_hyps and not _ARITH_OPS.search(goal_text))


def _needs_case_split(hyp_text: str) -> bool:
    """Check if hypotheses suggest case analysis is needed."""
    # Sum types (⊎) or disjunction
    if "⊎" in hyp_text:
        return True
    # Dec, or pattern
    return bool(re.search(r"\b(Dec|inl|inr)\b", hyp_text))
