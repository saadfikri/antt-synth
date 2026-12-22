# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""antt-synth: automatic proof synthesis for AnTT.

Public API
----------
- :func:`synthesize_all_sync` / :func:`synthesize_all_async` — run synthesis
- :func:`parse_goals` — parse ``antt check --goals`` output
- :func:`classify` — classify a goal by category
- :func:`load_config` — load ``antt-synth.toml`` configuration
- :class:`Goal`, :class:`SynthesisResult`, :class:`TacticConfig` — core types
"""

__version__ = "0.2.0"

from .cache import TacticCache
from .classifier import GoalCategory, classify
from .config import SynthConfig, load_config
from .discovery import DiscoveryConfig, DiscoveryResult
from .lemmas import FileContext, build_file_context
from .parser import Goal, Hypothesis, parse_goals
from .reporter import SynthesisReport, build_report, format_report
from .tactics import SynthesisResult, TacticConfig, synthesize_all_async, synthesize_all_sync

__all__ = [
    # Configuration
    "DiscoveryConfig",
    "DiscoveryResult",
    "FileContext",
    # Core types
    "Goal",
    "GoalCategory",
    "Hypothesis",
    "SynthConfig",
    "SynthesisReport",
    "SynthesisResult",
    "TacticCache",
    "TacticConfig",
    "__version__",
    # Functions
    "build_file_context",
    "build_report",
    "classify",
    "format_report",
    "load_config",
    "parse_goals",
    "synthesize_all_async",
    "synthesize_all_sync",
]
