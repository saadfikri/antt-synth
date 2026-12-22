# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Shared pytest fixtures for antt-synth tests."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

import pytest

# Add parent to path so synth package is importable
sys.path.insert(0, str(Path(__file__).parent.parent))

FIXTURES_DIR = Path(__file__).parent / "fixtures"
ANTT_BINARY = os.environ.get("ANTT_BINARY", "antt")


def _antt_available() -> bool:
    """Check if the antt binary is available."""
    return shutil.which(ANTT_BINARY) is not None


# Marker for integration tests that need the antt binary
requires_antt = pytest.mark.skipif(
    not _antt_available(),
    reason=f"antt binary not found (looked for: {ANTT_BINARY})",
)


@pytest.fixture
def fixtures_dir() -> Path:
    """Path to the test fixtures directory."""
    return FIXTURES_DIR


@pytest.fixture
def arithmetic_fixture() -> Path:
    """Path to the arithmetic test fixture."""
    return FIXTURES_DIR / "arithmetic.antt"


@pytest.fixture
def definitional_fixture() -> Path:
    """Path to the definitional test fixture."""
    return FIXTURES_DIR / "definitional.antt"


@pytest.fixture
def mixed_fixture() -> Path:
    """Path to the mixed test fixture."""
    return FIXTURES_DIR / "mixed.antt"


@pytest.fixture
def no_holes_fixture() -> Path:
    """Path to the no_holes test fixture."""
    return FIXTURES_DIR / "no_holes.antt"


@pytest.fixture
def tmp_antt_file(tmp_path: Path) -> Path:
    """Create a temporary .antt file for testing."""
    content = """\
from Prim.Native.Nat use suc, zero, ℕ, ◌+◌
from std.Path use refl, ◌≡◌

pub test_goal : (n : ℕ) → n ≡ n
test_goal n = ?test_goal
"""
    file = tmp_path / "test.antt"
    file.write_text(content, encoding="utf-8")
    return file


@pytest.fixture
def sample_goals():
    """Create sample Goal objects for testing."""
    from synth.parser import Goal, Hypothesis

    return [
        Goal(
            file="test.antt",
            line=4,
            col=14,
            name="add_zero",
            function="add_zero",
            hypotheses=[Hypothesis(name="n", type="ℕ")],
            goal_type="n + 0 ≡ n",
        ),
        Goal(
            file="test.antt",
            line=7,
            col=16,
            name="add_comm",
            function="add_comm",
            hypotheses=[
                Hypothesis(name="a", type="ℕ"),
                Hypothesis(name="b", type="ℕ"),
            ],
            goal_type="a + b ≡ b + a",
        ),
        Goal(
            file="test.antt",
            line=10,
            col=12,
            name="id_nat",
            function="id_nat",
            hypotheses=[Hypothesis(name="n", type="ℕ")],
            goal_type="n ≡ n",
        ),
    ]
