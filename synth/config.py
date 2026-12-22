# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Configuration loading and management.

Configuration sources (highest to lowest priority):
1. CLI arguments
2. Environment variables (ANTT_SYNTH_*)
3. Config file (antt-synth.toml)
4. Built-in defaults

Config file search order:
1. Explicit --config path
2. ./antt-synth.toml
3. <project-root>/antt-synth.toml (if antt-project.json found)
"""

from __future__ import annotations

import contextlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# tomli is in stdlib as tomllib from 3.11+
if sys.version_info >= (3, 11):
    import tomllib
else:
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ImportError:
        tomllib = None  # type: ignore[assignment]


# Sentinel for "not set" (distinct from None)
_UNSET: Any = object()

# Config file name
CONFIG_FILENAME = "antt-synth.toml"

# Environment variable prefix
ENV_PREFIX = "ANTT_SYNTH_"


@dataclass
class SynthConfig:
    """Full configuration for antt-synth.

    All fields have sensible defaults. Config loading merges sources
    with the priority: CLI > env > file > defaults.
    """

    # Binary and execution
    antt_binary: str = "antt"
    timeout_per_tactic: float = 30.0
    timeout_total: float = 600.0
    max_parallel: int = 1

    # Tactics
    enabled_tactics: list[str] | None = None  # None = all
    max_tactics_per_goal: int = 7

    # File handling
    backup: bool = True
    dry_run: bool = False

    # Report
    report_format: str = "text"  # text, markdown, json

    # Logging
    log_level: str = "INFO"  # DEBUG, INFO, WARNING, ERROR
    log_file: str | None = None  # None = stderr only
    color: bool = True

    # Cache
    cache_enabled: bool = True
    cache_file: str | None = None  # None = auto (.antt-synth-cache.json)

    # Source config file path (for reference)
    config_path: Path | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize config to a dict (for logging/debugging)."""
        return {
            "antt_binary": self.antt_binary,
            "timeout_per_tactic": self.timeout_per_tactic,
            "timeout_total": self.timeout_total,
            "max_parallel": self.max_parallel,
            "enabled_tactics": self.enabled_tactics,
            "max_tactics_per_goal": self.max_tactics_per_goal,
            "backup": self.backup,
            "dry_run": self.dry_run,
            "report_format": self.report_format,
            "log_level": self.log_level,
            "log_file": self.log_file,
            "color": self.color,
            "cache_enabled": self.cache_enabled,
            "cache_file": self.cache_file,
            "config_path": str(self.config_path) if self.config_path else None,
        }


def load_config(
    config_path: Path | None = None,
    search_dir: Path | None = None,
) -> SynthConfig:
    """Load configuration from file, environment, and defaults.

    Args:
        config_path: Explicit path to config file. If None, searches.
        search_dir: Directory to search for config file. Defaults to cwd.

    Returns:
        Merged SynthConfig.
    """
    config = SynthConfig()

    # 1. Find and load config file
    file_path = config_path or _find_config_file(search_dir or Path.cwd())
    if file_path and file_path.exists():
        file_values = _load_toml(file_path)
        _apply_file_config(config, file_values)
        config.config_path = file_path

    # 2. Apply environment variables
    _apply_env_config(config)

    # 3. Validate
    _validate_config(config)

    return config


def _find_config_file(search_dir: Path) -> Path | None:
    """Search for antt-synth.toml in standard locations."""
    # Current directory
    candidate = search_dir / CONFIG_FILENAME
    if candidate.exists():
        return candidate

    # Walk up to find project root (antt-project.json)
    current = search_dir
    for _ in range(10):  # max depth
        project_file = current / "antt-project.json"
        if project_file.exists():
            candidate = current / CONFIG_FILENAME
            if candidate.exists():
                return candidate
            break
        parent = current.parent
        if parent == current:
            break
        current = parent

    return None


def _load_toml(path: Path) -> dict[str, Any]:
    """Load a TOML file and return the parsed dict."""
    if tomllib is None:
        # No TOML support available
        return {}

    try:
        with open(path, "rb") as f:
            return tomllib.load(f)  # type: ignore[no-any-return]
    except Exception:
        return {}


def _apply_file_config(config: SynthConfig, data: dict[str, Any]) -> None:
    """Apply values from a parsed TOML config file."""
    synth = data.get("synth", {})
    tactics = data.get("tactics", {})
    report = data.get("report", {})
    logging = data.get("logging", {})
    cache = data.get("cache", {})

    # [synth] section
    if "antt_binary" in synth:
        config.antt_binary = str(synth["antt_binary"])
    if "timeout_per_tactic" in synth:
        config.timeout_per_tactic = float(synth["timeout_per_tactic"])
    if "timeout_total" in synth:
        config.timeout_total = float(synth["timeout_total"])
    if "max_parallel" in synth:
        config.max_parallel = int(synth["max_parallel"])
    if "backup" in synth:
        config.backup = bool(synth["backup"])

    # [tactics] section
    if "enabled" in tactics:
        config.enabled_tactics = list(tactics["enabled"])
    if "max_per_goal" in tactics:
        config.max_tactics_per_goal = int(tactics["max_per_goal"])

    # [report] section
    if "format" in report:
        config.report_format = str(report["format"])

    # [logging] section
    if "level" in logging:
        config.log_level = str(logging["level"]).upper()
    if "file" in logging:
        config.log_file = str(logging["file"])
    if "color" in logging:
        config.color = bool(logging["color"])

    # [cache] section
    if "enabled" in cache:
        config.cache_enabled = bool(cache["enabled"])
    if "file" in cache:
        config.cache_file = str(cache["file"])


def _apply_env_config(config: SynthConfig) -> None:
    """Apply values from environment variables."""
    env_map: dict[str, tuple[str, type]] = {
        "BINARY": ("antt_binary", str),
        "TIMEOUT": ("timeout_per_tactic", float),
        "TIMEOUT_TOTAL": ("timeout_total", float),
        "PARALLEL": ("max_parallel", int),
        "TACTICS": ("enabled_tactics", str),  # comma-separated
        "BACKUP": ("backup", bool),
        "FORMAT": ("report_format", str),
        "LOG_LEVEL": ("log_level", str),
        "LOG_FILE": ("log_file", str),
        "COLOR": ("color", bool),
        "CACHE": ("cache_enabled", bool),
        "CACHE_FILE": ("cache_file", str),
    }

    for env_suffix, (attr, type_) in env_map.items():
        value = os.environ.get(f"{ENV_PREFIX}{env_suffix}")
        if value is None:
            continue

        if attr == "enabled_tactics":
            setattr(config, attr, value.split(","))
        elif type_ is bool:
            setattr(config, attr, value.lower() in ("1", "true", "yes"))
        elif type_ is int:
            with contextlib.suppress(ValueError):
                setattr(config, attr, int(value))
        elif type_ is float:
            with contextlib.suppress(ValueError):
                setattr(config, attr, float(value))
        else:
            setattr(config, attr, value)


def merge_cli_args(config: SynthConfig, args: Any) -> SynthConfig:
    """Merge CLI arguments into config (highest priority).

    Args:
        config: Base config from file + env.
        args: argparse.Namespace with CLI arguments.

    Returns:
        Updated config (same object, mutated).
    """
    if hasattr(args, "antt") and args.antt != "antt":
        config.antt_binary = args.antt
    if hasattr(args, "timeout") and args.timeout != 30.0:
        config.timeout_per_tactic = args.timeout
    if hasattr(args, "parallel") and args.parallel != 1:
        config.max_parallel = args.parallel
    if hasattr(args, "tactics") and args.tactics:
        config.enabled_tactics = args.tactics.split(",")
    if hasattr(args, "dry_run") and args.dry_run:
        config.dry_run = True
    if hasattr(args, "no_backup") and args.no_backup:
        config.backup = False
    if hasattr(args, "format") and args.format:
        config.report_format = args.format
    if hasattr(args, "verbose") and args.verbose:
        config.log_level = "DEBUG"
    if hasattr(args, "quiet") and args.quiet:
        config.log_level = "ERROR"
    if hasattr(args, "config") and args.config:
        # Reload from explicit config path
        reloaded = load_config(config_path=Path(args.config))
        # Keep CLI overrides
        reloaded_dict = reloaded.to_dict()
        for key in ("antt_binary", "timeout_per_tactic", "max_parallel",
                     "enabled_tactics", "dry_run", "backup", "report_format",
                     "log_level"):
            if getattr(config, key) != getattr(SynthConfig(), key):
                reloaded_dict[key] = getattr(config, key)
        return reloaded

    return config


_VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "WARN", "ERROR"}
_VALID_FORMATS = {"text", "markdown", "json"}


def _validate_config(config: SynthConfig) -> None:
    """Validate configuration values and clamp to safe ranges.

    Silently corrects invalid values to sensible defaults rather than
    crashing, since config may come from external sources (env, file).
    """
    # Timeouts must be positive
    if config.timeout_per_tactic <= 0:
        config.timeout_per_tactic = 30.0
    if config.timeout_total <= 0:
        config.timeout_total = 600.0

    # Parallelism must be >= 1
    if config.max_parallel < 1:
        config.max_parallel = 1

    # Max tactics per goal must be >= 1
    if config.max_tactics_per_goal < 1:
        config.max_tactics_per_goal = 7

    # Log level must be valid
    if config.log_level.upper() not in _VALID_LOG_LEVELS:
        config.log_level = "INFO"
    else:
        config.log_level = config.log_level.upper()

    # Report format must be valid
    if config.report_format not in _VALID_FORMATS:
        config.report_format = "text"


# Example config content for generating antt-synth.toml.example
EXAMPLE_CONFIG = """\
# antt-synth configuration
# Place this file as antt-synth.toml in your project root.

[synth]
# Path to the antt binary (default: "antt" in PATH)
# antt_binary = "antt"

# Timeout per tactic attempt in seconds
timeout_per_tactic = 30

# Total timeout per file in seconds
timeout_total = 600

# Max parallel workers (reserved for future use)
max_parallel = 1

# Create .bak backup before patching files
backup = true

[tactics]
# Tactics to try (comment out to use all available)
# enabled = ["refl", "omega", "grind", "cc", "simp", "search"]

# Max tactics to try per goal
max_per_goal = 7

[report]
# Default report format: text, markdown, json
format = "text"

[logging]
# Log level: DEBUG, INFO, WARNING, ERROR
level = "INFO"

# Log to file (in addition to stderr)
# file = "antt-synth.log"

# Colored output
color = true

[cache]
# Enable tactic result caching
enabled = true

# Cache file location (default: .antt-synth-cache.json in project root)
# file = ".antt-synth-cache.json"
"""
