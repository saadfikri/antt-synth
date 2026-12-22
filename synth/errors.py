# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Error types and resilience utilities for antt-synth.

Provides:
- Structured error types for different failure modes
- Signal handling for safe file restoration on SIGINT/SIGTERM
- Context manager for safe in-place file modification
"""

from __future__ import annotations

import signal
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

from .log import get_logger

# --- Structured error types ---


class SynthError(Exception):
    """Base error for antt-synth."""

    def __init__(self, message: str, *, context: dict[str, object] | None = None) -> None:
        super().__init__(message)
        self.context = context or {}


class AnttBinaryNotFoundError(SynthError):
    """The antt binary was not found."""

    def __init__(self, binary: str) -> None:
        super().__init__(
            f"antt binary not found: {binary!r}. "
            "Ensure AnTT is installed and available in PATH, "
            "or set the --antt flag / ANTT_SYNTH_BINARY env var.",
            context={"binary": binary},
        )


class AnttCheckError(SynthError):
    """antt check returned an unexpected error."""

    def __init__(self, file: Path, exit_code: int, stderr: str) -> None:
        super().__init__(
            f"antt check failed on {file.name} (exit {exit_code}): {stderr[:200]}",
            context={"file": str(file), "exit_code": exit_code, "stderr": stderr},
        )


class TacticTimeoutError(SynthError):
    """A tactic attempt timed out."""

    def __init__(self, goal_name: str, tactic: str, timeout: float) -> None:
        super().__init__(
            f"tactic {tactic!r} timed out on ?{goal_name} after {timeout:.1f}s",
            context={"goal": goal_name, "tactic": tactic, "timeout": timeout},
        )


class FileRestoreError(SynthError):
    """Failed to restore a file to its original content."""

    def __init__(self, file: Path, reason: str) -> None:
        super().__init__(
            f"failed to restore {file.name}: {reason}",
            context={"file": str(file), "reason": reason},
        )


class ParseError(SynthError):
    """Failed to parse antt output."""

    def __init__(self, message: str, output: str) -> None:
        super().__init__(
            f"parse error: {message}",
            context={"output": output[:500]},
        )


# --- Signal handling for safe cleanup ---

# Global state for file restore on signal
_restore_registry: dict[str, tuple[Path, str]] = {}


def register_file_restore(key: str, file: Path, original_content: str) -> None:
    """Register a file to be restored on unexpected termination.

    Args:
        key: Unique key for this registration (e.g., file path string).
        file: Path to the file to restore.
        original_content: Original content to restore.
    """
    _restore_registry[key] = (file, original_content)


def unregister_file_restore(key: str) -> None:
    """Remove a file from the restore registry."""
    _restore_registry.pop(key, None)


def _signal_handler(signum: int, frame: object) -> None:
    """Handle SIGINT/SIGTERM by restoring files and exiting."""
    log = get_logger()
    sig_name = signal.Signals(signum).name if hasattr(signal, "Signals") else str(signum)
    log.warning(f"received {sig_name}, restoring files...")

    for _key, (file, content) in _restore_registry.items():
        try:
            file.write_text(content, encoding="utf-8")
            log.info(f"  restored {file.name}")
        except OSError as e:
            log.error(f"  failed to restore {file.name}: {e}")

    _restore_registry.clear()
    sys.exit(128 + signum)


def install_signal_handlers() -> None:
    """Install signal handlers for SIGINT and SIGTERM.

    Call this once at program startup to ensure safe file restoration
    on Ctrl-C or process termination.
    """
    signal.signal(signal.SIGINT, _signal_handler)
    signal.signal(signal.SIGTERM, _signal_handler)


# --- Context manager for safe file modification ---


@contextmanager
def safe_file_modify(file: Path) -> Generator[tuple[str, Callable[[str], None]], None, None]:
    """Context manager for safe in-place file modification.

    Saves the original content, registers it for signal-based restoration,
    and guarantees restoration on exit (normal or exceptional).

    Usage:
        with safe_file_modify(file) as (original, write):
            write(patched_content)
            # ... verify ...
            # On exit (normal or error), original is restored

    Yields:
        (original_content, write_fn) where write_fn accepts new content.
    """
    key = str(file.resolve())
    original = file.read_text(encoding="utf-8")
    register_file_restore(key, file, original)

    def write_content(content: str) -> None:
        file.write_text(content, encoding="utf-8")

    try:
        yield original, write_content
    finally:
        # Always restore
        try:
            file.write_text(original, encoding="utf-8")
        except OSError as e:
            log = get_logger()
            log.error(f"CRITICAL: failed to restore {file.name}: {e}")
            raise FileRestoreError(file, str(e)) from e
        finally:
            unregister_file_restore(key)
