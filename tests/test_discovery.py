# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the discovery module (discovery.py).

All tests mock subprocess.run / asyncio.create_subprocess_exec
so no actual antt binary is needed.
"""

import asyncio
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from synth.discovery import (
    DiscoveryConfig,
    DiscoveryResult,
    _parse_summary,
    check_tactic_async,
    check_tactic_sync,
    discover_goals_async,
    discover_goals_sync,
)

# --- Fake antt output ---

FAKE_GOALS_OUTPUT = """\
test.antt:5:14: goal ?add_zero in `add_zero`
    n : ℕ
  ⊢ n + 0 ≡ n
test.antt:8:14: goal ?zero_add in `zero_add`
    n : ℕ
  ⊢ 0 + n ≡ n
test.antt: 0 declaration(s) admitted, 0 rejected, 2 with holes (admitted by their signatures: --allow-holes)
"""

FAKE_NO_GOALS_OUTPUT = """\
test.antt: 2 declaration(s) admitted, 0 rejected, 0 with holes
"""

FAKE_REJECTED_OUTPUT = """\
test.antt:5:14: TypeError: in `bad_fn`: expected ℕ, got Bool
test.antt: 0 declaration(s) admitted, 1 rejected, 0 with holes
"""

FAKE_CHECK_OK_NO_GOAL = """\
test.antt: 2 declaration(s) admitted, 0 rejected, 0 with holes
"""

FAKE_CHECK_OK_REMAINING_GOAL = """\
test.antt:8:14: goal ?other_hole in `other_fn`
    n : ℕ
  ⊢ something
test.antt: 0 declaration(s) admitted, 0 rejected, 1 with holes
"""


def _mock_proc(stdout: str = "", stderr: str = "", returncode: int = 0):
    """Create a mock CompletedProcess."""
    proc = MagicMock(spec=subprocess.CompletedProcess)
    proc.stdout = stdout
    proc.stderr = stderr
    proc.returncode = returncode
    return proc


# --- _parse_summary tests ---


class TestParseSummary:
    def test_parses_standard_format(self):
        result = DiscoveryResult(
            stdout="test.antt: 5 declaration(s) admitted, 1 rejected, 3 with holes",
            stderr="",
            exit_code=0,
            file=Path("test.antt"),
        )
        _parse_summary(result)
        assert result.admitted == 5
        assert result.rejected == 1
        assert result.with_holes == 3

    def test_parses_with_allow_holes_suffix(self):
        result = DiscoveryResult(
            stdout="test.antt: 0 declaration(s) admitted, 0 rejected, 2 with holes (admitted by their signatures: --allow-holes)",
            stderr="",
            exit_code=0,
            file=Path("test.antt"),
        )
        _parse_summary(result)
        assert result.with_holes == 2

    def test_parses_declared_format(self):
        result = DiscoveryResult(
            stdout="test.antt: 3 declared, 0 rejected, 1 with holes",
            stderr="",
            exit_code=0,
            file=Path("test.antt"),
        )
        _parse_summary(result)
        assert result.admitted == 3
        assert result.with_holes == 1

    def test_no_summary_line(self):
        result = DiscoveryResult(
            stdout="some random output",
            stderr="",
            exit_code=0,
            file=Path("test.antt"),
        )
        _parse_summary(result)
        assert result.admitted == 0
        assert result.rejected == 0
        assert result.with_holes == 0


# --- DiscoveryResult properties ---


class TestDiscoveryResult:
    def test_success(self):
        r = DiscoveryResult(stdout="", stderr="", exit_code=0, file=Path("t"))
        assert r.success is True

    def test_not_success(self):
        r = DiscoveryResult(stdout="", stderr="", exit_code=1, file=Path("t"))
        assert r.success is False

    def test_has_errors(self):
        r = DiscoveryResult(stdout="", stderr="", exit_code=2, file=Path("t"))
        assert r.has_errors is True

    def test_has_holes(self):
        r = DiscoveryResult(stdout="", stderr="", exit_code=0, file=Path("t"), with_holes=3)
        assert r.has_holes is True

    def test_no_holes(self):
        r = DiscoveryResult(stdout="", stderr="", exit_code=0, file=Path("t"), with_holes=0)
        assert r.has_holes is False


# --- discover_goals_sync tests ---


class TestDiscoverGoalsSync:
    def test_discovers_goals(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(stdout=FAKE_GOALS_OUTPUT)):
            result = discover_goals_sync(f)

        assert result.exit_code == 0
        assert result.with_holes == 2
        assert "goal ?add_zero" in result.stdout

    def test_no_goals(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(stdout=FAKE_NO_GOALS_OUTPUT)):
            result = discover_goals_sync(f)

        assert result.success is True
        assert result.with_holes == 0

    def test_timeout_handled(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", side_effect=subprocess.TimeoutExpired("antt", 30)):
            result = discover_goals_sync(f, DiscoveryConfig(timeout=30))

        assert result.exit_code == 3
        assert "timeout" in result.stderr

    def test_binary_not_found(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", side_effect=FileNotFoundError()):
            result = discover_goals_sync(f)

        assert result.exit_code == 2
        assert "not found" in result.stderr

    def test_uses_config_binary(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc()) as mock:
            config = DiscoveryConfig(antt_binary="/custom/antt", no_cache=False)
            discover_goals_sync(f, config)

        cmd = mock.call_args[0][0]
        assert cmd[0] == "/custom/antt"
        assert "--no-cache" not in cmd

    def test_includes_no_cache_flag(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc()) as mock:
            discover_goals_sync(f, DiscoveryConfig(no_cache=True))

        cmd = mock.call_args[0][0]
        assert "--no-cache" in cmd

    def test_cwd_set_to_file_parent(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc()) as mock:
            discover_goals_sync(f)

        assert mock.call_args[1]["cwd"] == f.parent


# --- check_tactic_sync tests ---


class TestCheckTacticSync:
    def test_success_no_goal(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(
            stdout=FAKE_CHECK_OK_NO_GOAL, returncode=0
        )):
            assert check_tactic_sync(f, goal_name="add_zero") is True

    def test_goal_still_present(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        # Goal is still in output = tactic didn't solve it
        stdout_with_goal = "test.antt:5:14: goal ?add_zero in `add_zero`\n  ⊢ n + 0 ≡ n\n"
        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(
            stdout=stdout_with_goal, returncode=0
        )):
            assert check_tactic_sync(f, goal_name="add_zero") is False

    def test_other_goal_ok(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        # Different goal still present, but ours is gone
        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(
            stdout=FAKE_CHECK_OK_REMAINING_GOAL, returncode=0
        )):
            assert check_tactic_sync(f, goal_name="add_zero") is True

    def test_nonzero_exit_code(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(returncode=1)):
            assert check_tactic_sync(f) is False

    def test_rejected_in_output(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(
            stdout=FAKE_REJECTED_OUTPUT, returncode=0
        )):
            assert check_tactic_sync(f) is False

    def test_timeout_returns_false(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", side_effect=subprocess.TimeoutExpired("antt", 30)):
            assert check_tactic_sync(f) is False

    def test_binary_not_found_returns_false(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", side_effect=FileNotFoundError()):
            assert check_tactic_sync(f) is False

    def test_no_goal_name_just_checks_exit_code(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        with patch("synth.discovery.subprocess.run", return_value=_mock_proc(
            stdout=FAKE_CHECK_OK_NO_GOAL, returncode=0
        )):
            assert check_tactic_sync(f, goal_name=None) is True


# --- discover_goals_async tests ---


class TestDiscoverGoalsAsync:
    def test_discovers_goals(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        async def run():
            mock_proc = AsyncMock()
            mock_proc.communicate.return_value = (
                FAKE_GOALS_OUTPUT.encode(),
                b"",
            )
            mock_proc.returncode = 0

            with patch("synth.discovery.asyncio.create_subprocess_exec", return_value=mock_proc):
                return await discover_goals_async(f)

        result = asyncio.run(run())
        assert result.with_holes == 2

    def test_timeout_handled(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        async def run():
            mock_proc = AsyncMock()
            mock_proc.communicate.side_effect = asyncio.TimeoutError()

            with patch("synth.discovery.asyncio.create_subprocess_exec", return_value=mock_proc):
                return await discover_goals_async(f, DiscoveryConfig(timeout=5))

        result = asyncio.run(run())
        assert result.exit_code == 3
        assert "timeout" in result.stderr


# --- check_tactic_async tests ---


class TestCheckTacticAsync:
    def test_success(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        async def run():
            mock_proc = AsyncMock()
            mock_proc.communicate.return_value = (
                FAKE_CHECK_OK_NO_GOAL.encode(),
                b"",
            )
            mock_proc.returncode = 0

            with patch("synth.discovery.asyncio.create_subprocess_exec", return_value=mock_proc):
                return await check_tactic_async(f, goal_name="add_zero")

        assert asyncio.run(run()) is True

    def test_goal_still_present(self, tmp_path):
        f = tmp_path / "test.antt"
        f.write_text("dummy", encoding="utf-8")

        async def run():
            stdout = "test.antt:5:14: goal ?add_zero in `add_zero`\n  ⊢ n + 0 ≡ n\n"
            mock_proc = AsyncMock()
            mock_proc.communicate.return_value = (stdout.encode(), b"")
            mock_proc.returncode = 0

            with patch("synth.discovery.asyncio.create_subprocess_exec", return_value=mock_proc):
                return await check_tactic_async(f, goal_name="add_zero")

        assert asyncio.run(run()) is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
