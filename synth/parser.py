# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Parse structured goal information from antt check --goals output."""

from __future__ import annotations

import re
from dataclasses import dataclass, field


@dataclass
class Hypothesis:
    """A hypothesis in a goal context."""

    name: str
    type: str

    def __str__(self) -> str:
        return f"{self.name} : {self.type}"


@dataclass
class Goal:
    """A single goal extracted from antt check output."""

    file: str
    line: int
    col: int
    name: str  # e.g. "add_zero" (without the ?)
    function: str  # e.g. "add_zero"
    hypotheses: list[Hypothesis] = field(default_factory=list)
    goal_type: str = ""  # e.g. "n + 0 ≡ n"
    computed: str | None = None  # e.g. simplified form
    unfolded: str | None = None  # e.g. "suc n ≤ n + 1"
    info: str | None = None  # extra annotations

    @property
    def location(self) -> str:
        return f"{self.file}:{self.line}:{self.col}"

    def __str__(self) -> str:
        parts = [f"?{self.name} in `{self.function}` at {self.location}"]
        for h in self.hypotheses:
            parts.append(f"    {h}")
        goal_str = f"  ⊢ {self.goal_type}"
        if self.computed:
            goal_str += f"  (computed: {self.computed})"
        if self.unfolded:
            goal_str += f"  (unfolded: {self.unfolded})"
        parts.append(goal_str)
        return "\n".join(parts)


# Regex patterns for parsing antt check --goals output
# Example: arithmetic.antt:9:14: goal ?add_zero in `add_zero`
_GOAL_HEADER = re.compile(
    r"^(.+?):(\d+):(\d+): goal \?(\w+) in `([^`]+)`$"
)

# Example:     n : ℕ
_HYPOTHESIS = re.compile(
    r"^    (\S+) : (.+)$"
)

# Example:   ⊢ n + 0 ≡ n
# With computed:   ⊢ length (x ∷ xs) ≡ 1 + length xs  (computed: suc (length xs) ≡ 1 + length xs)
# With unfolded:   ⊢ n < n + 1  (unfolded: suc n ≤ n + 1)
# With info:   ⊢ pred n + 1 ≡ n  (`pred n` computes no further: `pred` matches on `n`)
_GOAL_LINE = re.compile(
    r"^  ⊢ (.+)$"
)

# Error pattern: file:line:col: ErrorType: in `function`: message
_ERROR = re.compile(
    r"^(.+?):(\d+):(\d+): (\w+): in `([^`]+)`: (.+)$"
)

# Summary pattern
_SUMMARY = re.compile(
    r"(\d+) declaration\(s\) admitted, (\d+) rejected, (\d+) with holes"
)


def parse_goals(output: str) -> list[Goal]:
    """Parse goals from antt check --goals output.

    Args:
        output: The stdout from `antt check --allow-holes --goals FILE`.

    Returns:
        List of Goal objects, one per open goal.
    """
    goals: list[Goal] = []
    current_goal: Goal | None = None

    for line in output.splitlines():
        # Try goal header
        m = _GOAL_HEADER.match(line)
        if m:
            if current_goal is not None:
                goals.append(current_goal)
            current_goal = Goal(
                file=m.group(1),
                line=int(m.group(2)),
                col=int(m.group(3)),
                name=m.group(4),
                function=m.group(5),
            )
            continue

        if current_goal is None:
            continue

        # Try hypothesis
        m = _HYPOTHESIS.match(line)
        if m:
            current_goal.hypotheses.append(
                Hypothesis(name=m.group(1), type=m.group(2))
            )
            continue

        # Try goal line (the turnstile line)
        m = _GOAL_LINE.match(line)
        if m:
            raw = m.group(1)
            (
                current_goal.goal_type,
                current_goal.computed,
                current_goal.unfolded,
                current_goal.info,
            ) = _parse_goal_body(raw)
            continue

    # Don't forget the last goal
    if current_goal is not None:
        goals.append(current_goal)

    return goals


def _parse_goal_body(raw: str) -> tuple[str, str | None, str | None, str | None]:
    """Parse the body of a goal line, extracting annotations.

    The goal line after ⊢ can contain:
    - The main goal type
    - (computed: ...) - simplified form
    - (unfolded: ...) - unfolded form
    - (`...` computes no further: ...) - info annotation

    Annotations appear as parenthesized segments with balanced parens,
    separated by two spaces from the goal type and from each other.

    Returns:
        (goal_type, computed, unfolded, info)
    """
    computed = None
    unfolded = None
    info = None

    # Strategy: find annotation blocks separated by "  (" (two spaces + open paren).
    # Each annotation is a balanced-paren group starting with a keyword.
    # We scan from the end to avoid issues with nested parens in the goal type.

    annotations: list[str] = []
    remaining = raw

    # Repeatedly find the last "  (" pattern and extract the balanced group
    while True:
        idx = remaining.rfind("  (")
        if idx < 0:
            break

        # Extract the balanced paren group starting at idx+2
        paren_start = idx + 2
        group = _extract_balanced(remaining, paren_start)
        if group is None:
            break

        annotations.insert(0, group)
        remaining = remaining[:idx]

    # Parse each annotation
    for ann in annotations:
        # Remove outer parens
        inner = ann[1:-1]  # strip ( and )

        if inner.startswith("computed: "):
            computed = inner[len("computed: "):]
        elif inner.startswith("unfolded: "):
            unfolded = inner[len("unfolded: "):]
        elif inner.startswith("`"):
            info = ann  # keep full form with parens
        else:
            info = ann

    return remaining.strip(), computed, unfolded, info


def _extract_balanced(text: str, start: int) -> str | None:
    """Extract a balanced-parentheses group starting at position start.

    Returns the full substring including the outer parens, or None if
    the parens don't balance before end of string.
    """
    if start >= len(text) or text[start] != "(":
        return None

    depth = 0
    for i in range(start, len(text)):
        if text[i] == "(":
            depth += 1
        elif text[i] == ")":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]
    return None


def parse_errors(output: str) -> list[dict[str, str | int]]:
    """Parse error messages from antt check output.

    Args:
        output: Combined stdout+stderr from antt check.

    Returns:
        List of error dicts with file, line, col, type, function, message.
    """
    errors = []
    for line in output.splitlines():
        m = _ERROR.match(line)
        if m:
            errors.append({
                "file": m.group(1),
                "line": int(m.group(2)),
                "col": int(m.group(3)),
                "type": m.group(4),
                "function": m.group(5),
                "message": m.group(6),
            })
    return errors


def parse_summary(output: str) -> dict[str, int]:
    """Parse the summary line from antt check output.

    Returns:
        Dict with 'admitted', 'rejected', 'with_holes' counts,
        or empty dict if no summary found.
    """
    for line in output.splitlines():
        m = _SUMMARY.search(line)
        if m:
            return {
                "admitted": int(m.group(1)),
                "rejected": int(m.group(2)),
                "with_holes": int(m.group(3)),
            }
    return {}
