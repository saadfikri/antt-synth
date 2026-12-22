# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Goal discovery via `antt check --allow-holes --goals`."""

from __future__ import annotations

import asyncio
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class DiscoveryResult:
    """Result of running antt check on a file."""

    stdout: str
    stderr: str
    exit_code: int
    file: Path
    # Parsed from the summary line
    admitted: int = 0
    rejected: int = 0
    with_holes: int = 0

    @property
    def success(self) -> bool:
        return self.exit_code == 0

    @property
    def has_holes(self) -> bool:
        return self.with_holes > 0

    @property
    def has_errors(self) -> bool:
        return self.exit_code == 2  # usage error


@dataclass
class DiscoveryConfig:
    """Configuration for the discovery engine."""

    antt_binary: str = "antt"
    timeout: float = 120.0
    no_cache: bool = True
    extra_flags: list[str] = field(default_factory=list)


def discover_goals_sync(
    file: Path,
    config: DiscoveryConfig | None = None,
) -> DiscoveryResult:
    """Run antt check synchronously and return structured output.

    Args:
        file: Path to the .antt file to check.
        config: Discovery configuration. Uses defaults if None.

    Returns:
        DiscoveryResult with stdout, stderr, exit code, and parsed summary.
    """
    if config is None:
        config = DiscoveryConfig()

    cmd = [
        config.antt_binary,
        "check",
        "--allow-holes",
        "--goals",
    ]
    if config.no_cache:
        cmd.append("--no-cache")
    cmd.extend(config.extra_flags)
    cmd.append(str(file))

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=config.timeout,
            cwd=file.parent,
        )
    except subprocess.TimeoutExpired:
        return DiscoveryResult(
            stdout="",
            stderr=f"timeout after {config.timeout}s",
            exit_code=3,
            file=file,
        )
    except FileNotFoundError:
        return DiscoveryResult(
            stdout="",
            stderr=f"antt binary not found: {config.antt_binary}",
            exit_code=2,
            file=file,
        )

    result = DiscoveryResult(
        stdout=proc.stdout,
        stderr=proc.stderr,
        exit_code=proc.returncode,
        file=file,
    )

    # Parse summary line from stdout
    _parse_summary(result)
    return result


async def discover_goals_async(
    file: Path,
    config: DiscoveryConfig | None = None,
) -> DiscoveryResult:
    """Run antt check asynchronously and return structured output."""
    if config is None:
        config = DiscoveryConfig()

    cmd = [
        config.antt_binary,
        "check",
        "--allow-holes",
        "--goals",
    ]
    if config.no_cache:
        cmd.append("--no-cache")
    cmd.extend(config.extra_flags)
    cmd.append(str(file))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=file.parent,
        )
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(), timeout=config.timeout
        )
    except asyncio.TimeoutError:
        return DiscoveryResult(
            stdout="",
            stderr=f"timeout after {config.timeout}s",
            exit_code=3,
            file=file,
        )
    except FileNotFoundError:
        return DiscoveryResult(
            stdout="",
            stderr=f"antt binary not found: {config.antt_binary}",
            exit_code=2,
            file=file,
        )

    result = DiscoveryResult(
        stdout=stdout_bytes.decode("utf-8", errors="replace"),
        stderr=stderr_bytes.decode("utf-8", errors="replace"),
        exit_code=proc.returncode or 0,
        file=file,
    )

    _parse_summary(result)
    return result


def check_tactic_sync(
    file: Path,
    config: DiscoveryConfig | None = None,
    goal_name: str | None = None,
) -> bool:
    """Run antt check --allow-holes --goals and verify the tactic worked.

    Strategy: we use --allow-holes so that OTHER holes don't cause failure.
    We verify success by checking that:
    1. Exit code is 0 (no rejections)
    2. The specific goal_name is no longer listed in the output

    If goal_name is None, we just check exit code 0 and no rejections.
    """
    if config is None:
        config = DiscoveryConfig()

    cmd = [config.antt_binary, "check", "--allow-holes", "--goals"]
    if config.no_cache:
        cmd.append("--no-cache")
    cmd.extend(config.extra_flags)
    cmd.append(str(file))

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=config.timeout,
            cwd=file.parent,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError):
        return False

    if proc.returncode != 0:
        return False

    # Check that the specific goal is no longer listed
    if goal_name:
        # Look for "goal ?GOAL_NAME in" in the output
        pattern = re.compile(r"goal \?" + re.escape(goal_name) + r"\b")
        if pattern.search(proc.stdout):
            return False  # Goal still present = tactic didn't solve it

    # Also check for "rejected" in summary
    if "rejected" in proc.stdout:
        m = re.search(r"(\d+) rejected", proc.stdout)
        if m and int(m.group(1)) > 0:
            return False

    return True


async def check_tactic_async(
    file: Path,
    config: DiscoveryConfig | None = None,
    goal_name: str | None = None,
) -> bool:
    """Async version of check_tactic_sync."""
    if config is None:
        config = DiscoveryConfig()

    cmd = [config.antt_binary, "check", "--allow-holes", "--goals"]
    if config.no_cache:
        cmd.append("--no-cache")
    cmd.extend(config.extra_flags)
    cmd.append(str(file))

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=file.parent,
        )
        stdout_bytes, _ = await asyncio.wait_for(
            proc.communicate(), timeout=config.timeout
        )
    except (asyncio.TimeoutError, FileNotFoundError):
        return False

    if proc.returncode != 0:
        return False

    stdout = stdout_bytes.decode("utf-8", errors="replace")

    if goal_name:
        pattern = re.compile(r"goal \?" + re.escape(goal_name) + r"\b")
        if pattern.search(stdout):
            return False

    if "rejected" in stdout:
        m = re.search(r"(\d+) rejected", stdout)
        if m and int(m.group(1)) > 0:
            return False

    return True


def _parse_summary(result: DiscoveryResult) -> None:
    """Parse the summary line from antt check output.

    Format examples:
        file.antt: 2 declaration(s) admitted, 0 rejected, 0 with holes
        file.antt: 0 declared, 0 rejected, 16 with holes (...)
    """
    # The summary is typically the last meaningful line of stdout
    for line in result.stdout.splitlines():
        # Match: FILE: N declaration(s) admitted, N rejected, N with holes
        m = re.search(
            r"(\d+) declaration\(s\) admitted, (\d+) rejected, (\d+) with holes",
            line,
        )
        if m:
            result.admitted = int(m.group(1))
            result.rejected = int(m.group(2))
            result.with_holes = int(m.group(3))
            return

        # Also match the simpler format
        m = re.search(
            r"(\d+) declared, (\d+) rejected, (\d+) with holes",
            line,
        )
        if m:
            result.admitted = int(m.group(1))
            result.rejected = int(m.group(2))
            result.with_holes = int(m.group(3))
            return
