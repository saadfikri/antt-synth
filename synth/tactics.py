# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Tactic engine: try tactics for each goal and verify with AnTT.

Strategy: since AnTT's module system requires files to be registered by name,
we cannot use temporary files for verification. Instead, we:
1. Save the original file content in memory
2. Patch the file in-place with the candidate tactic
3. Run `antt check --no-cache` on the original file
4. Restore the original content
5. Repeat for the next tactic

File restoration is guaranteed by signal handlers (SIGINT/SIGTERM)
and by try/finally blocks. The cache avoids redundant `antt check`
calls for structurally identical goals.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .cache import TacticCache, compute_goal_signature
from .classifier import GoalCategory, classify, get_tactics_for_goal
from .discovery import DiscoveryConfig, check_tactic_async, check_tactic_sync
from .errors import register_file_restore, unregister_file_restore
from .lemmas import FileContext
from .log import get_logger
from .parser import Goal
from .patcher import Patch
from .tactic_gen import generate_tactics


@dataclass
class TacticAttempt:
    """Record of a single tactic attempt on a goal."""

    goal_name: str
    function: str
    tactic: str
    success: bool
    elapsed_s: float
    error: str | None = None
    cached: bool = False


@dataclass
class SynthesisResult:
    """Result of synthesis for a single goal."""

    goal: Goal
    category: GoalCategory
    solved: bool
    tactic: str | None = None
    attempts: list[TacticAttempt] = field(default_factory=list)
    elapsed_s: float = 0.0

    @property
    def num_attempts(self) -> int:
        return len(self.attempts)

    def to_patch(self) -> Patch | None:
        """Return patch info if solved."""
        if self.solved and self.tactic:
            return Patch(
                hole_name=self.goal.name,
                tactic=self.tactic,
                line=self.goal.line,
                function=self.goal.function,
            )
        return None


@dataclass
class TacticConfig:
    """Configuration for the tactic engine."""

    timeout_per_tactic: float = 30.0
    max_tactics: int = 12  # max tactics to try per goal (increased for generated)
    enabled_tactics: list[str] | None = None  # None = all
    discovery_config: DiscoveryConfig | None = None
    cache: TacticCache | None = None
    file_context: FileContext | None = None  # For parametric tactic generation
    use_generated_tactics: bool = True  # Whether to try generated tactics


# All available tactics, in a reasonable default order
ALL_TACTICS = ["refl", "omega", "grind", "cc", "simp", "grind_qf", "search"]


def _patch_content(content: str, hole_name: str, tactic: str) -> str:
    """Replace ?hole_name with tactic in content string."""
    pattern = re.compile(r"\?" + re.escape(hole_name) + r"(?!\w)")
    return pattern.sub(tactic, content, count=1)


def _goal_signature(goal: Goal) -> str:
    """Compute cache signature for a goal."""
    hyp_types = [h.type for h in goal.hypotheses]
    return compute_goal_signature(goal.goal_type, hyp_types, goal.computed)


def synthesize_goal_sync(
    file: Path,
    goal: Goal,
    config: TacticConfig | None = None,
) -> SynthesisResult:
    """Try tactics for a single goal, synchronously.

    For each tactic in priority order:
    1. Check cache for known results
    2. Patch the file in-place with the candidate tactic
    3. Run `antt check --no-cache` on the file
    4. Restore the original content
    5. If exit code 0 -> success, record tactic

    Args:
        file: Path to the .antt file.
        goal: The goal to synthesize a proof for.
        config: Tactic engine configuration.

    Returns:
        SynthesisResult with the outcome and all attempts.
    """
    if config is None:
        config = TacticConfig()

    log = get_logger()
    cache = config.cache
    disc_config = config.discovery_config or DiscoveryConfig()
    disc_config.timeout = config.timeout_per_tactic

    category = classify(goal)
    tactics = _get_ordered_tactics(goal, config)
    sig = _goal_signature(goal)

    result = SynthesisResult(goal=goal, category=category, solved=False)
    start = time.monotonic()

    # Check cache for a known success
    if cache:
        cached_tactic = cache.lookup_success(sig)
        if cached_tactic and cached_tactic in tactics:
            # Move cached tactic to front
            tactics = [cached_tactic] + [t for t in tactics if t != cached_tactic]
            log.debug(f"cache hit for ?{goal.name}", tactic=cached_tactic)

    # Save original content and register for signal safety
    original_content = file.read_text(encoding="utf-8")
    restore_key = f"goal:{file}:{goal.name}"
    register_file_restore(restore_key, file, original_content)

    try:
        for tactic in tactics:
            # Skip known failures from cache
            if cache and cache.is_known_failure(sig, tactic):
                log.debug(f"skipping {tactic} for ?{goal.name} (cached failure)")
                continue

            attempt_start = time.monotonic()

            try:
                patched = _patch_content(original_content, goal.name, tactic)
                if patched == original_content:
                    continue
                file.write_text(patched, encoding="utf-8")

                success = check_tactic_sync(file, disc_config, goal_name=goal.name)

                elapsed = time.monotonic() - attempt_start
                attempt = TacticAttempt(
                    goal_name=goal.name,
                    function=goal.function,
                    tactic=tactic,
                    success=success,
                    elapsed_s=elapsed,
                )
                result.attempts.append(attempt)

                # Update cache
                if cache:
                    cache.record(sig, tactic, success)

                if success:
                    result.solved = True
                    result.tactic = tactic
                    log.tactic_attempt(goal.name, tactic, True, elapsed)
                    break
                else:
                    log.tactic_attempt(goal.name, tactic, False, elapsed)

            except Exception as e:
                elapsed = time.monotonic() - attempt_start
                result.attempts.append(TacticAttempt(
                    goal_name=goal.name,
                    function=goal.function,
                    tactic=tactic,
                    success=False,
                    elapsed_s=elapsed,
                    error=str(e),
                ))
                log.tactic_attempt(goal.name, tactic, False, elapsed, error=str(e))

    finally:
        file.write_text(original_content, encoding="utf-8")
        unregister_file_restore(restore_key)

    result.elapsed_s = time.monotonic() - start
    return result


async def synthesize_goal_async(
    file: Path,
    goal: Goal,
    config: TacticConfig | None = None,
) -> SynthesisResult:
    """Try tactics for a single goal, asynchronously.

    Note: since we patch the file in-place, only one goal can be synthesized
    at a time per file. Use synthesize_all_sequential for multiple goals.
    """
    if config is None:
        config = TacticConfig()

    get_logger()
    cache = config.cache
    disc_config = config.discovery_config or DiscoveryConfig()
    disc_config.timeout = config.timeout_per_tactic

    category = classify(goal)
    tactics = _get_ordered_tactics(goal, config)
    sig = _goal_signature(goal)

    result = SynthesisResult(goal=goal, category=category, solved=False)
    start = time.monotonic()

    if cache:
        cached_tactic = cache.lookup_success(sig)
        if cached_tactic and cached_tactic in tactics:
            tactics = [cached_tactic] + [t for t in tactics if t != cached_tactic]

    original_content = file.read_text(encoding="utf-8")
    restore_key = f"goal:{file}:{goal.name}"
    register_file_restore(restore_key, file, original_content)

    try:
        for tactic in tactics:
            if cache and cache.is_known_failure(sig, tactic):
                continue

            attempt_start = time.monotonic()

            try:
                patched = _patch_content(original_content, goal.name, tactic)
                if patched == original_content:
                    continue
                file.write_text(patched, encoding="utf-8")

                success = await check_tactic_async(file, disc_config, goal_name=goal.name)

                elapsed = time.monotonic() - attempt_start
                attempt = TacticAttempt(
                    goal_name=goal.name,
                    function=goal.function,
                    tactic=tactic,
                    success=success,
                    elapsed_s=elapsed,
                )
                result.attempts.append(attempt)

                if cache:
                    cache.record(sig, tactic, success)

                if success:
                    result.solved = True
                    result.tactic = tactic
                    break

            except Exception as e:
                elapsed = time.monotonic() - attempt_start
                result.attempts.append(TacticAttempt(
                    goal_name=goal.name,
                    function=goal.function,
                    tactic=tactic,
                    success=False,
                    elapsed_s=elapsed,
                    error=str(e),
                ))
    finally:
        file.write_text(original_content, encoding="utf-8")
        unregister_file_restore(restore_key)

    result.elapsed_s = time.monotonic() - start
    return result


def synthesize_all_sync(
    file: Path,
    goals: list[Goal],
    config: TacticConfig | None = None,
) -> list[SynthesisResult]:
    """Synthesize proofs for all goals, sequentially.

    Goals are processed one at a time. When a goal is solved, it stays
    patched for subsequent goals (so they see a consistent file state).

    Args:
        file: Path to the .antt file.
        goals: List of goals to synthesize.
        config: Tactic engine configuration.

    Returns:
        List of SynthesisResult, one per goal.
    """
    if config is None:
        config = TacticConfig()

    log = get_logger()
    cache = config.cache
    disc_config = config.discovery_config or DiscoveryConfig()
    disc_config.timeout = config.timeout_per_tactic

    results: list[SynthesisResult] = []

    # Save original content for full restore at end
    original_content = file.read_text(encoding="utf-8")
    working_content = original_content

    # Register for signal safety
    restore_key = f"all:{file}"
    register_file_restore(restore_key, file, original_content)

    try:
        for goal in goals:
            category = classify(goal)
            tactics = _get_ordered_tactics(goal, config)
            sig = _goal_signature(goal)

            # Check cache
            if cache:
                cached_tactic = cache.lookup_success(sig)
                if cached_tactic and cached_tactic in tactics:
                    tactics = [cached_tactic] + [t for t in tactics if t != cached_tactic]
                    log.debug(f"cache hit for ?{goal.name}", tactic=cached_tactic)

            synth_result = SynthesisResult(goal=goal, category=category, solved=False)
            goal_start = time.monotonic()

            for tactic in tactics:
                if cache and cache.is_known_failure(sig, tactic):
                    log.debug(f"skipping {tactic} for ?{goal.name} (cached failure)")
                    continue

                attempt_start = time.monotonic()

                try:
                    patched = _patch_content(working_content, goal.name, tactic)
                    if patched == working_content:
                        continue
                    file.write_text(patched, encoding="utf-8")

                    success = check_tactic_sync(file, disc_config, goal_name=goal.name)

                    elapsed = time.monotonic() - attempt_start
                    synth_result.attempts.append(TacticAttempt(
                        goal_name=goal.name,
                        function=goal.function,
                        tactic=tactic,
                        success=success,
                        elapsed_s=elapsed,
                    ))

                    if cache:
                        cache.record(sig, tactic, success)

                    if success:
                        synth_result.solved = True
                        synth_result.tactic = tactic
                        working_content = patched
                        log.tactic_attempt(goal.name, tactic, True, elapsed)
                        break
                    else:
                        log.tactic_attempt(goal.name, tactic, False, elapsed)

                except Exception as e:
                    elapsed = time.monotonic() - attempt_start
                    synth_result.attempts.append(TacticAttempt(
                        goal_name=goal.name,
                        function=goal.function,
                        tactic=tactic,
                        success=False,
                        elapsed_s=elapsed,
                        error=str(e),
                    ))
                    log.tactic_attempt(goal.name, tactic, False, elapsed, error=str(e))

            synth_result.elapsed_s = time.monotonic() - goal_start

            # Restore working content (not the failed attempt)
            file.write_text(working_content, encoding="utf-8")

            results.append(synth_result)

    finally:
        # Restore original file
        file.write_text(original_content, encoding="utf-8")
        unregister_file_restore(restore_key)

    # Save cache at end
    if cache:
        cache.save()

    return results


async def synthesize_all_async(
    file: Path,
    goals: list[Goal],
    config: TacticConfig | None = None,
    max_parallel: int = 1,
) -> list[SynthesisResult]:
    """Synthesize proofs for all goals.

    Since we modify the file in-place, goals must be processed sequentially
    for a single file (max_parallel is reserved for multi-file scenarios).
    """
    results: list[SynthesisResult] = []

    original_content = file.read_text(encoding="utf-8")
    working_content = original_content

    if config is None:
        config = TacticConfig()

    get_logger()
    cache = config.cache
    disc_config = config.discovery_config or DiscoveryConfig()
    disc_config.timeout = config.timeout_per_tactic

    restore_key = f"all_async:{file}"
    register_file_restore(restore_key, file, original_content)

    try:
        for goal in goals:
            category = classify(goal)
            tactics = _get_ordered_tactics(goal, config)
            sig = _goal_signature(goal)

            if cache:
                cached_tactic = cache.lookup_success(sig)
                if cached_tactic and cached_tactic in tactics:
                    tactics = [cached_tactic] + [t for t in tactics if t != cached_tactic]

            synth_result = SynthesisResult(goal=goal, category=category, solved=False)
            goal_start = time.monotonic()

            for tactic in tactics:
                if cache and cache.is_known_failure(sig, tactic):
                    continue

                attempt_start = time.monotonic()

                try:
                    patched = _patch_content(working_content, goal.name, tactic)
                    if patched == working_content:
                        continue
                    file.write_text(patched, encoding="utf-8")

                    success = await check_tactic_async(file, disc_config, goal_name=goal.name)

                    elapsed = time.monotonic() - attempt_start
                    synth_result.attempts.append(TacticAttempt(
                        goal_name=goal.name,
                        function=goal.function,
                        tactic=tactic,
                        success=success,
                        elapsed_s=elapsed,
                    ))

                    if cache:
                        cache.record(sig, tactic, success)

                    if success:
                        synth_result.solved = True
                        synth_result.tactic = tactic
                        working_content = patched
                        break

                except Exception as e:
                    elapsed = time.monotonic() - attempt_start
                    synth_result.attempts.append(TacticAttempt(
                        goal_name=goal.name,
                        function=goal.function,
                        tactic=tactic,
                        success=False,
                        elapsed_s=elapsed,
                        error=str(e),
                    ))

            synth_result.elapsed_s = time.monotonic() - goal_start
            file.write_text(working_content, encoding="utf-8")
            results.append(synth_result)

    finally:
        file.write_text(original_content, encoding="utf-8")
        unregister_file_restore(restore_key)

    if cache:
        cache.save()

    return results


def _get_ordered_tactics(goal: Goal, config: TacticConfig) -> list[str]:
    """Get the ordered list of tactics to try for a goal.

    Strategy:
    1. Start with classifier-recommended bare tactics
    2. Filter by enabled_tactics if specified
    3. Append generated parametric tactics (rw h refl, grind (lemma), etc.)
    4. Limit to max_tactics

    Respects config.enabled_tactics and config.max_tactics.
    """
    tactics = get_tactics_for_goal(goal)

    # Filter to enabled tactics
    if config.enabled_tactics:
        enabled = set(config.enabled_tactics)
        tactics = [t for t in tactics if t in enabled]
        # Add any enabled tactics not already in the list
        for t in config.enabled_tactics:
            if t not in tactics:
                tactics.append(t)

    # Append generated parametric tactics
    if config.use_generated_tactics:
        generated = generate_tactics(
            goal,
            context=config.file_context,
            max_generated=config.max_tactics,
        )
        for gen in generated:
            tactic_str = gen.tactic
            if tactic_str not in tactics:
                tactics.append(tactic_str)

    # Limit
    return tactics[: config.max_tactics]
