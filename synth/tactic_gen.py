# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Parametric tactic generator for antt-synth.

Generates tactic strings with arguments from goal context. While bare
tactics (omega, refl, grind) are tried first, many goals need
parameterized tactics:

    grind (lemma1, lemma2)      — grind with lemma hints
    rw h refl                   — rewrite using hypothesis equality
    rw⁻¹ h refl                 — reverse rewrite
    rw (h1, h2) refl            — multi-step rewrite
    simp (fn1, fn2)             — simplify with function definitions
    cc (h1, h2)                 — congruence closure with hints
    grw (h, rules)              — generalized rewriting
    first_of (tactic1, tactic2) — try first that succeeds

This module analyzes goal structure and hypotheses to generate
concrete tactic strings that can be substituted for ?holes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .lemmas import FileContext
    from .parser import Goal


@dataclass
class GeneratedTactic:
    """A tactic string generated from goal context.

    Attributes:
        tactic: The full tactic string to substitute (e.g. "rw h refl").
        base: The base tactic name (e.g. "rw").
        priority: Higher = try earlier. Used to sort among generated tactics.
        reason: Human-readable explanation of why this was generated.
    """

    tactic: str
    base: str
    priority: float = 1.0
    reason: str = ""


def generate_tactics(
    goal: Goal,
    context: FileContext | None = None,
    max_generated: int = 10,
) -> list[GeneratedTactic]:
    """Generate parameterized tactic strings for a goal.

    Analyzes the goal's hypotheses, type, and file context to produce
    tactic strings with arguments. These are tried after bare tactics
    fail.

    Args:
        goal: The parsed Goal to synthesize for.
        context: Optional FileContext with imports and local declarations.
        max_generated: Maximum number of generated tactics.

    Returns:
        List of GeneratedTactic, sorted by priority (highest first).
    """
    generated: list[GeneratedTactic] = []

    # 1. Hypothesis-based rewrites
    generated.extend(_generate_rw_tactics(goal))

    # 2. Hypothesis-based congruence closure
    generated.extend(_generate_cc_tactics(goal))

    # 3. Grind with hypothesis hints
    generated.extend(_generate_grind_with_hyps(goal))

    # 4. Grind with lemma hints (from file context)
    if context:
        generated.extend(_generate_grind_with_lemmas(goal, context))

    # 5. Simp with local function definitions
    if context:
        generated.extend(_generate_simp_with_defs(goal, context))

    # 6. Generalized rewriting (grw)
    generated.extend(_generate_grw_tactics(goal))

    # 7. First-of combinators for promising combos
    generated.extend(_generate_first_of(goal, generated))

    # Sort by priority, limit
    generated.sort(key=lambda t: -t.priority)
    return generated[:max_generated]


def _generate_rw_tactics(goal: Goal) -> list[GeneratedTactic]:
    """Generate rw/rw⁻¹ tactics from equality hypotheses.

    When a hypothesis has type `a ≡ b`:
    - If `a` appears in the goal → try `rw h refl`
    - If `b` appears in the goal → try `rw⁻¹ h refl`
    - With multiple hyps → try `rw (h1, h2) refl`
    """
    results: list[GeneratedTactic] = []
    eq_hyps = _find_equality_hypotheses(goal)

    for hyp_name, lhs, rhs in eq_hyps:
        # Forward rewrite: rw h refl
        if lhs in goal.goal_type:
            results.append(GeneratedTactic(
                tactic=f"rw {hyp_name} refl",
                base="rw",
                priority=4.0,
                reason=f"hypothesis {hyp_name} : {lhs} ≡ {rhs} rewrites in goal",
            ))

        # Reverse rewrite: rw⁻¹ h refl
        if rhs in goal.goal_type:
            results.append(GeneratedTactic(
                tactic=f"rw⁻¹ {hyp_name} refl",
                base="rw⁻¹",
                priority=3.5,
                reason=f"reverse of {hyp_name} : {lhs} ≡ {rhs} rewrites in goal",
            ))

    # Multi-hypothesis rewrite: rw (h1, h2) refl
    if len(eq_hyps) >= 2:
        fwd_hyps = [h for h, lhs, _ in eq_hyps if lhs in goal.goal_type]
        if len(fwd_hyps) >= 2:
            hyp_list = ", ".join(fwd_hyps[:3])
            results.append(GeneratedTactic(
                tactic=f"rw ({hyp_list}) refl",
                base="rw",
                priority=3.0,
                reason=f"multi-rewrite with {hyp_list}",
            ))

    return results


def _generate_cc_tactics(goal: Goal) -> list[GeneratedTactic]:
    """Generate cc tactics from equality hypotheses.

    cc (congruence closure) is effective when:
    - Goal is `f a ≡ f b` and we have `a ≡ b`
    - Multiple equalities chain together
    """
    results: list[GeneratedTactic] = []
    eq_hyps = _find_equality_hypotheses(goal)

    if not eq_hyps:
        return results

    # cc with individual equality hints
    for hyp_name, _, _ in eq_hyps:
        results.append(GeneratedTactic(
            tactic=f"cc {hyp_name}",
            base="cc",
            priority=2.5,
            reason=f"congruence closure with {hyp_name}",
        ))

    # cc with all equality hypotheses
    if len(eq_hyps) >= 2:
        all_names = ", ".join(h for h, _, _ in eq_hyps[:4])
        results.append(GeneratedTactic(
            tactic=f"cc ({all_names})",
            base="cc",
            priority=2.0,
            reason="congruence closure with all equality hypotheses",
        ))

    return results


def _generate_grind_with_hyps(goal: Goal) -> list[GeneratedTactic]:
    """Generate grind with hypothesis hints.

    Grind is more powerful when given specific hypotheses as hints.
    Try grind (h) for each hypothesis, and grind (h1, h2) for pairs.
    """
    results: list[GeneratedTactic] = []
    hyps = goal.hypotheses

    if not hyps:
        return results

    # Only use hypotheses that have useful types (not just type annotations)
    useful_hyps = []
    for h in hyps:
        # Skip hypotheses that are just type variables or simple types
        if "≡" in h.type or "≤" in h.type or "<" in h.type or "→" in h.type:
            useful_hyps.append(h.name)

    # grind (h) for each useful hypothesis
    for name in useful_hyps[:3]:
        results.append(GeneratedTactic(
            tactic=f"grind ({name})",
            base="grind",
            priority=2.0,
            reason=f"grind with hypothesis {name}",
        ))

    # grind (h1, h2) for pairs
    if len(useful_hyps) >= 2:
        pair = f"{useful_hyps[0]}, {useful_hyps[1]}"
        results.append(GeneratedTactic(
            tactic=f"grind ({pair})",
            base="grind",
            priority=1.8,
            reason=f"grind with hypothesis pair ({pair})",
        ))

    return results


def _generate_grind_with_lemmas(
    goal: Goal,
    context: FileContext,
) -> list[GeneratedTactic]:
    """Generate grind with discovered lemma hints.

    Uses the FileContext to find lemmas whose names suggest relevance
    to the goal (e.g., add_comm for a goal about addition commutativity).
    """
    from .lemmas import find_relevant_lemmas

    results: list[GeneratedTactic] = []

    hyp_types = [h.type for h in goal.hypotheses]
    relevant = find_relevant_lemmas(context, goal.goal_type, hyp_types)

    # grind (lemma) for top relevant lemmas
    for lemma in relevant[:3]:
        results.append(GeneratedTactic(
            tactic=f"grind ({lemma})",
            base="grind",
            priority=1.5,
            reason=f"grind with discovered lemma {lemma}",
        ))

    # grind (lemma1, lemma2) for top pair
    if len(relevant) >= 2:
        pair = f"{relevant[0]}, {relevant[1]}"
        results.append(GeneratedTactic(
            tactic=f"grind ({pair})",
            base="grind",
            priority=1.3,
            reason=f"grind with discovered lemma pair ({pair})",
        ))

    return results


def _generate_simp_with_defs(
    goal: Goal,
    context: FileContext,
) -> list[GeneratedTactic]:
    """Generate simp with function name hints.

    When the goal mentions a function that is locally defined,
    simp (function_name) can unfold it.
    """
    results: list[GeneratedTactic] = []

    # Find function names that appear in the goal type
    goal_text = goal.goal_type
    for decl in context.local_decls:
        if decl.name in goal_text and decl.name != goal.function:
            results.append(GeneratedTactic(
                tactic=f"simp ({decl.name})",
                base="simp",
                priority=1.5,
                reason=f"simp unfolding {decl.name} which appears in goal",
            ))

    return results[:3]  # Limit


def _generate_grw_tactics(goal: Goal) -> list[GeneratedTactic]:
    """Generate grw (generalized rewriting) tactics.

    grw is used for rewriting under non-equality relations (≤, <)
    or when standard rw doesn't apply due to congruence constraints.

    Pattern: grw (h, rules) rest
    """
    results: list[GeneratedTactic] = []

    # Find ordering hypotheses
    order_hyps = []
    for h in goal.hypotheses:
        if "≤" in h.type or "<" in h.type:
            order_hyps.append(h.name)

    if not order_hyps:
        return results

    # grw (h) for ordering hypotheses
    for name in order_hyps[:2]:
        results.append(GeneratedTactic(
            tactic=f"grw ({name})",
            base="grw",
            priority=1.5,
            reason=f"generalized rewriting with {name}",
        ))

    # Also try with equality hypotheses combined
    eq_hyps = _find_equality_hypotheses(goal)
    if eq_hyps and order_hyps:
        combined = f"{eq_hyps[0][0]}, {order_hyps[0]}"
        results.append(GeneratedTactic(
            tactic=f"grw ({combined})",
            base="grw",
            priority=1.3,
            reason=f"grw with equality + ordering ({combined})",
        ))

    return results


def _generate_first_of(
    goal: Goal,
    existing: list[GeneratedTactic],
) -> list[GeneratedTactic]:
    """Generate first_of combinators from existing generated tactics.

    Combines promising tactic pairs:
    - first_of (rw h refl, omega)
    - first_of (cc h, grind)
    """
    results: list[GeneratedTactic] = []

    # Find the best rw and best cc tactics
    best_rw = next((t for t in existing if t.base == "rw"), None)
    best_cc = next((t for t in existing if t.base == "cc"), None)

    if best_rw:
        results.append(GeneratedTactic(
            tactic=f"first_of ({best_rw.tactic}, omega)",
            base="first_of",
            priority=1.0,
            reason="first_of: try rewrite then omega",
        ))

    if best_cc:
        results.append(GeneratedTactic(
            tactic=f"first_of ({best_cc.tactic}, grind)",
            base="first_of",
            priority=0.8,
            reason="first_of: try cc then grind",
        ))

    return results


def _find_equality_hypotheses(goal: Goal) -> list[tuple[str, str, str]]:
    """Extract equality hypotheses from a goal.

    Returns:
        List of (hyp_name, lhs, rhs) for each h : lhs ≡ rhs.
    """
    results: list[tuple[str, str, str]] = []
    for h in goal.hypotheses:
        m = re.match(r"(.+)\s*≡\s*(.+)", h.type)
        if m:
            results.append((h.name, m.group(1).strip(), m.group(2).strip()))
    return results
