# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Structured logging for antt-synth.

Provides a lightweight structured logger with:
- 4 levels: DEBUG, INFO, WARNING, ERROR
- Colored terminal output (optional)
- File logging (optional)
- Context-aware formatting (goal, tactic, timing)
- Machine-readable structured output for CI

Usage:
    from synth.log import get_logger
    log = get_logger()
    log.info("discovering goals", file="Lib.antt")
    log.debug("trying tactic", goal="add_zero", tactic="omega")
    log.error("tactic failed", goal="add_zero", tactic="refl", elapsed=0.3)
"""

from __future__ import annotations

import contextlib
import os
import sys
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import IO, Any, TextIO


class Level(IntEnum):
    """Log levels."""

    DEBUG = 10
    INFO = 20
    WARNING = 30
    ERROR = 40


# Parse level from string
_LEVEL_MAP: dict[str, Level] = {
    "DEBUG": Level.DEBUG,
    "INFO": Level.INFO,
    "WARNING": Level.WARNING,
    "WARN": Level.WARNING,
    "ERROR": Level.ERROR,
}

# ANSI color codes
_COLORS: dict[Level, str] = {
    Level.DEBUG: "\033[90m",    # gray
    Level.INFO: "\033[36m",     # cyan
    Level.WARNING: "\033[33m",  # yellow
    Level.ERROR: "\033[31m",    # red
}
_BOLD = "\033[1m"
_DIM = "\033[2m"
_RESET = "\033[0m"


def parse_level(s: str) -> Level:
    """Parse a log level string into a Level enum."""
    return _LEVEL_MAP.get(s.upper(), Level.INFO)


@dataclass
class LogConfig:
    """Configuration for the logger."""

    level: Level = Level.INFO
    color: bool = True
    file: Path | None = None
    prefix: str = "synth"
    stream: TextIO = sys.stderr  # type: ignore[assignment]  # stderr satisfies TextIO

    @classmethod
    def from_config(cls, config: Any) -> LogConfig:
        """Create LogConfig from a SynthConfig."""
        return cls(
            level=parse_level(getattr(config, "log_level", "INFO")),
            color=getattr(config, "color", True),
            file=Path(config.log_file) if getattr(config, "log_file", None) else None,
        )


class Logger:
    """Structured logger for antt-synth.

    Outputs formatted log messages to stderr and optionally to a file.
    Supports structured key-value context in log messages.
    """

    def __init__(self, config: LogConfig | None = None) -> None:
        self._config = config or LogConfig()
        self._file_handle: IO[str] | None = None

        # Detect if color is supported
        if self._config.color:
            self._config.color = _supports_color(self._config.stream)

        # Open file if configured
        if self._config.file:
            with contextlib.suppress(OSError):
                self._file_handle = open(
                    self._config.file, "a", encoding="utf-8"
                )

    def close(self) -> None:
        """Close the file handle if open."""
        if self._file_handle:
            self._file_handle.close()
            self._file_handle = None

    @property
    def level(self) -> Level:
        return self._config.level

    @level.setter
    def level(self, value: Level) -> None:
        self._config.level = value

    def is_enabled(self, level: Level) -> bool:
        """Check if a log level is enabled."""
        return level >= self._config.level

    def debug(self, msg: str, **kwargs: Any) -> None:
        """Log a debug message."""
        self._log(Level.DEBUG, msg, **kwargs)

    def info(self, msg: str, **kwargs: Any) -> None:
        """Log an info message."""
        self._log(Level.INFO, msg, **kwargs)

    def warning(self, msg: str, **kwargs: Any) -> None:
        """Log a warning message."""
        self._log(Level.WARNING, msg, **kwargs)

    def error(self, msg: str, **kwargs: Any) -> None:
        """Log an error message."""
        self._log(Level.ERROR, msg, **kwargs)

    def goal_start(self, goal_name: str, function: str, category: str) -> None:
        """Log the start of goal synthesis."""
        self.info(
            f"synthesizing ?{goal_name}",
            function=function,
            category=category,
        )

    def tactic_attempt(
        self,
        goal_name: str,
        tactic: str,
        success: bool,
        elapsed: float,
        error: str | None = None,
    ) -> None:
        """Log a tactic attempt result."""
        if success:
            self.info(
                f"  ?{goal_name} SOLVED",
                tactic=tactic,
                elapsed=f"{elapsed:.1f}s",
            )
        else:
            msg = f"  ?{goal_name} failed"
            if error:
                self.debug(msg, tactic=tactic, elapsed=f"{elapsed:.1f}s", error=error)
            else:
                self.debug(msg, tactic=tactic, elapsed=f"{elapsed:.1f}s")

    def goal_result(
        self,
        goal_name: str,
        solved: bool,
        tactic: str | None = None,
        attempts: int = 0,
        elapsed: float = 0.0,
    ) -> None:
        """Log the final result for a goal."""
        if solved:
            self.info(
                f"  ?{goal_name:<20s} SOLVED with {tactic}",
                attempts=attempts,
                elapsed=f"{elapsed:.1f}s",
            )
        else:
            self.warning(
                f"  ?{goal_name:<20s} FAILED",
                attempts=attempts,
                elapsed=f"{elapsed:.1f}s",
            )

    def summary(
        self,
        total: int,
        solved: int,
        elapsed: float,
    ) -> None:
        """Log synthesis summary."""
        pct = (solved / total * 100) if total > 0 else 0
        self.info(
            f"{solved}/{total} goals solved ({pct:.0f}%) in {elapsed:.1f}s",
        )

    def _log(self, level: Level, msg: str, **kwargs: Any) -> None:
        """Internal log method."""
        if level < self._config.level:
            return

        formatted = self._format(level, msg, **kwargs)

        try:
            self._config.stream.write(formatted + "\n")
            self._config.stream.flush()
        except OSError:
            pass

        if self._file_handle:
            # File always gets plain text (no ANSI)
            plain = self._format_plain(level, msg, **kwargs)
            try:
                self._file_handle.write(plain + "\n")
                self._file_handle.flush()
            except OSError:
                pass

    def _format(self, level: Level, msg: str, **kwargs: Any) -> str:
        """Format a log message with optional color."""
        if self._config.color:
            return self._format_color(level, msg, **kwargs)
        return self._format_plain(level, msg, **kwargs)

    def _format_color(self, level: Level, msg: str, **kwargs: Any) -> str:
        """Format with ANSI colors."""
        color = _COLORS.get(level, "")
        level_name = level.name
        prefix = self._config.prefix

        parts = [
            f"{_DIM}[{prefix}]{_RESET}",
            f"{color}{level_name:>7s}{_RESET}",
            msg,
        ]

        if kwargs:
            kv = " ".join(f"{_DIM}{k}={_RESET}{v}" for k, v in kwargs.items())
            parts.append(kv)

        return " ".join(parts)

    def _format_plain(self, level: Level, msg: str, **kwargs: Any) -> str:
        """Format without colors."""
        prefix = self._config.prefix
        level_name = level.name
        parts = [f"[{prefix}] {level_name:>7s} {msg}"]

        if kwargs:
            kv = " ".join(f"{k}={v}" for k, v in kwargs.items())
            parts.append(kv)

        return " ".join(parts)


# Singleton logger instance
_logger: Logger | None = None


def get_logger() -> Logger:
    """Get the global logger instance."""
    global _logger
    if _logger is None:
        _logger = Logger()
    return _logger


def setup_logger(config: Any | None = None) -> Logger:
    """Initialize the global logger from config.

    Args:
        config: A SynthConfig or LogConfig. If None, uses defaults.

    Returns:
        The configured Logger instance.
    """
    global _logger

    if _logger is not None:
        _logger.close()

    if config is None:
        log_config = LogConfig()
    elif isinstance(config, LogConfig):
        log_config = config
    else:
        log_config = LogConfig.from_config(config)

    _logger = Logger(log_config)
    return _logger


def _supports_color(stream: TextIO) -> bool:
    """Check if the output stream supports ANSI colors."""
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    if not hasattr(stream, "isatty"):
        return False
    return stream.isatty()
