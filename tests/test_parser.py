# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the goal parser."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from synth.parser import parse_goals, parse_summary

# --- Real output from AnTT ---

ARITHMETIC_OUTPUT = """\
arithmetic.antt:9:14: goal ?add_zero in `add_zero`
    n : ℕ
  ⊢ n + 0 ≡ n
arithmetic.antt:12:16: goal ?add_comm in `add_comm`
    a : ℕ
    b : ℕ
  ⊢ a + b ≡ b + a
arithmetic.antt:15:19: goal ?add_assoc in `add_assoc`
    a : ℕ
    b : ℕ
    c : ℕ
  ⊢ a + b + c ≡ a + (b + c)
arithmetic.antt:29:11: goal ?bound in `bound`
    n : ℕ
  ⊢ n < n + 1  (unfolded: suc n ≤ n + 1)
arithmetic.antt:38:17: goal ?not_lt_self in `not_lt_self`
    a : ℕ
  ⊢ ¬ a < a  (computed: a < a → ⊥)
arithmetic.antt: 0 declaration(s) admitted, 0 rejected, 16 with holes
"""

DEFINITIONAL_OUTPUT = """\
definitional.antt:10:12: goal ?id_nat in `id_nat`
    n : ℕ
  ⊢ n ≡ n
definitional.antt:14:16: goal ?zero_is_zero in `zero_is_zero`
  ⊢ ◌≡◌ {A = ℕ} 0 0  (unfolded: Path ℕ 0 0)
definitional.antt:18:11: goal ?len_nil in `len_nil`
  ⊢ length {A = ℕ} [] ≡ 0  (computed: ◌≡◌ {A = ℕ} 0 0)
definitional.antt: 0 declaration(s) admitted, 0 rejected, 3 with holes
"""

MIXED_OUTPUT = """\
mixed.antt:10:13: goal ?self_eq in `self_eq`
    n : ℕ
  ⊢ n ≡ n
mixed.antt:14:16: goal ?add_comm in `add_comm`
    a : ℕ
    b : ℕ
  ⊢ a + b ≡ b + a
mixed.antt:21:17: goal ?len_cons in `len_cons`
    x : ℕ
    xs : List ℕ
  ⊢ length (x ∷ xs) ≡ 1 + length xs  (computed: suc (length xs) ≡ 1 + length xs)
mixed.antt: 0 declaration(s) admitted, 0 rejected, 3 with holes
"""

NO_HOLES_OUTPUT = """\
no_holes.antt: 2 declaration(s) admitted, 0 rejected, 0 with holes
"""


def test_parse_arithmetic_goals():
    goals = parse_goals(ARITHMETIC_OUTPUT)
    assert len(goals) == 5

    # First goal
    g0 = goals[0]
    assert g0.file == "arithmetic.antt"
    assert g0.line == 9
    assert g0.col == 14
    assert g0.name == "add_zero"
    assert g0.function == "add_zero"
    assert len(g0.hypotheses) == 1
    assert g0.hypotheses[0].name == "n"
    assert g0.hypotheses[0].type == "ℕ"
    assert g0.goal_type == "n + 0 ≡ n"
    assert g0.computed is None
    assert g0.unfolded is None

    # Second goal (two hypotheses)
    g1 = goals[1]
    assert g1.name == "add_comm"
    assert len(g1.hypotheses) == 2
    assert g1.hypotheses[0].name == "a"
    assert g1.hypotheses[1].name == "b"
    assert g1.goal_type == "a + b ≡ b + a"

    # Third goal (three hypotheses)
    g2 = goals[2]
    assert g2.name == "add_assoc"
    assert len(g2.hypotheses) == 3

    # Fourth goal (unfolded annotation)
    g3 = goals[3]
    assert g3.name == "bound"
    assert g3.goal_type == "n < n + 1"
    assert g3.unfolded == "suc n ≤ n + 1"

    # Fifth goal (computed annotation)
    g4 = goals[4]
    assert g4.name == "not_lt_self"
    assert "¬ a < a" in g4.goal_type
    assert g4.computed == "a < a → ⊥"


def test_parse_definitional_goals():
    goals = parse_goals(DEFINITIONAL_OUTPUT)
    assert len(goals) == 3

    # id_nat: simple, one hypothesis
    g0 = goals[0]
    assert g0.name == "id_nat"
    assert g0.goal_type == "n ≡ n"
    assert len(g0.hypotheses) == 1

    # zero_is_zero: no hypotheses, has unfolded
    g1 = goals[1]
    assert g1.name == "zero_is_zero"
    assert len(g1.hypotheses) == 0
    assert g1.unfolded == "Path ℕ 0 0"

    # len_nil: computed form
    g2 = goals[2]
    assert g2.name == "len_nil"
    assert g2.computed == "◌≡◌ {A = ℕ} 0 0"


def test_parse_mixed_goals():
    goals = parse_goals(MIXED_OUTPUT)
    assert len(goals) == 3

    # len_cons: has both computed and backtick info
    g2 = goals[2]
    assert g2.name == "len_cons"
    assert "length (x ∷ xs) ≡ 1 + length xs" in g2.goal_type
    assert g2.computed == "suc (length xs) ≡ 1 + length xs"


def test_parse_no_holes():
    goals = parse_goals(NO_HOLES_OUTPUT)
    assert len(goals) == 0


def test_parse_summary():
    summary = parse_summary(ARITHMETIC_OUTPUT)
    assert summary["admitted"] == 0
    assert summary["rejected"] == 0
    assert summary["with_holes"] == 16

    summary2 = parse_summary(NO_HOLES_OUTPUT)
    assert summary2["admitted"] == 2
    assert summary2["rejected"] == 0
    assert summary2["with_holes"] == 0


def test_parse_empty():
    goals = parse_goals("")
    assert goals == []
    summary = parse_summary("")
    assert summary == {}


def test_goal_location():
    goals = parse_goals(ARITHMETIC_OUTPUT)
    assert goals[0].location == "arithmetic.antt:9:14"


def test_goal_str():
    goals = parse_goals(ARITHMETIC_OUTPUT)
    s = str(goals[0])
    assert "?add_zero" in s
    assert "add_zero" in s
    assert "n + 0 ≡ n" in s


if __name__ == "__main__":
    test_parse_arithmetic_goals()
    test_parse_definitional_goals()
    test_parse_mixed_goals()
    test_parse_no_holes()
    test_parse_summary()
    test_parse_empty()
    test_goal_location()
    test_goal_str()
    print("All parser tests passed!")
