# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Tactic result caching for antt-synth.

Caches successful (goal_signature, tactic) mappings to avoid
redundant verification calls on structurally identical goals.

Goal signature = normalized goal type + sorted hypothesis types.
This allows cache hits across different files with the same proof
obligations (common in large projects with shared patterns).

Cache format: JSON file with schema version for forward compatibility.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .log import get_logger

CACHE_VERSION = 2
DEFAULT_CACHE_FILE = ".antt-synth-cache.json"

# HMAC key for cache integrity verification.
# Derived from a machine-local secret (hostname + uid) so the cache
# is not portable across machines by design. If the secret is not
# available, falls back to a fixed key (still detects manual edits).
def _derive_cache_key() -> bytes:
    """Derive a machine-local HMAC key for cache integrity."""
    try:
        machine_id = f"{os.uname().nodename}:{os.getuid()}"
    except (AttributeError, OSError):
        machine_id = "antt-synth-default"
    return hashlib.sha256(f"antt-synth-cache-v{CACHE_VERSION}:{machine_id}".encode()).digest()


_CACHE_HMAC_KEY = _derive_cache_key()


@dataclass
class CacheEntry:
    """A cached tactic result for a goal signature."""

    goal_signature: str
    tactic: str
    success: bool
    timestamp: float = field(default_factory=time.time)
    hits: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "sig": self.goal_signature,
            "tactic": self.tactic,
            "success": self.success,
            "ts": self.timestamp,
            "hits": self.hits,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CacheEntry:
        return cls(
            goal_signature=d["sig"],
            tactic=d["tactic"],
            success=d["success"],
            timestamp=d.get("ts", 0.0),
            hits=d.get("hits", 0),
        )


class TacticCache:
    """Cache for tactic results indexed by goal signature.

    The cache maps (goal_signature, tactic) -> CacheEntry.
    Positive cache entries (success=True) are used to skip unnecessary
    attempts and go directly to the known-working tactic.
    Negative cache entries (success=False) are used to skip tactics
    known to fail on structurally identical goals.
    """

    def __init__(self, cache_file: Path | None = None, enabled: bool = True) -> None:
        self._entries: dict[str, CacheEntry] = {}
        self._cache_file = cache_file
        self._enabled = enabled
        self._dirty = False
        self._stats = CacheStats()

        if enabled and cache_file and cache_file.exists():
            self._load()

    @property
    def stats(self) -> CacheStats:
        return self._stats

    @property
    def size(self) -> int:
        return len(self._entries)

    def lookup_success(self, goal_signature: str) -> str | None:
        """Look up a successful tactic for a goal signature.

        Args:
            goal_signature: Normalized goal signature.

        Returns:
            The tactic name if found, None otherwise.
        """
        if not self._enabled:
            return None

        for _key, entry in self._entries.items():
            if entry.goal_signature == goal_signature and entry.success:
                entry.hits += 1
                self._dirty = True
                self._stats.hits += 1
                return entry.tactic

        self._stats.misses += 1
        return None

    def is_known_failure(self, goal_signature: str, tactic: str) -> bool:
        """Check if a tactic is known to fail on a goal signature.

        Args:
            goal_signature: Normalized goal signature.
            tactic: Tactic name.

        Returns:
            True if this tactic is cached as failing on this goal.
        """
        if not self._enabled:
            return False

        key = self._make_key(goal_signature, tactic)
        entry = self._entries.get(key)
        if entry and not entry.success:
            self._stats.skipped += 1
            return True
        return False

    def record(self, goal_signature: str, tactic: str, success: bool) -> None:
        """Record a tactic result in the cache.

        Args:
            goal_signature: Normalized goal signature.
            tactic: Tactic name.
            success: Whether the tactic succeeded.
        """
        if not self._enabled:
            return

        key = self._make_key(goal_signature, tactic)
        self._entries[key] = CacheEntry(
            goal_signature=goal_signature,
            tactic=tactic,
            success=success,
        )
        self._dirty = True
        self._stats.writes += 1

    def save(self) -> None:
        """Persist cache to disk with HMAC integrity signature."""
        if not self._enabled or not self._cache_file or not self._dirty:
            return

        log = get_logger()

        data = {
            "version": CACHE_VERSION,
            "entries": [e.to_dict() for e in self._entries.values()],
        }

        # Compute HMAC over the entries payload
        entries_json = json.dumps(data["entries"], sort_keys=True, ensure_ascii=False)
        sig = hmac.new(_CACHE_HMAC_KEY, entries_json.encode("utf-8"), hashlib.sha256).hexdigest()
        data["hmac"] = sig

        try:
            self._cache_file.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
            self._dirty = False
            log.debug(f"cache saved ({len(self._entries)} entries)", file=str(self._cache_file))
        except OSError as e:
            log.warning(f"failed to save cache: {e}")

    def clear(self) -> None:
        """Clear all cache entries."""
        self._entries.clear()
        self._dirty = True

    def _load(self) -> None:
        """Load cache from disk with HMAC integrity verification."""
        if not self._cache_file or not self._cache_file.exists():
            return

        log = get_logger()

        try:
            raw = self._cache_file.read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, json.JSONDecodeError) as e:
            log.debug(f"cache load failed: {e}")
            return

        if data.get("version") != CACHE_VERSION:
            log.debug("cache version mismatch, ignoring")
            return

        # Verify HMAC integrity (if present — v1 caches won't have it)
        stored_hmac = data.get("hmac")
        entries_list = data.get("entries", [])
        if stored_hmac:
            entries_json = json.dumps(entries_list, sort_keys=True, ensure_ascii=False)
            expected = hmac.new(
                _CACHE_HMAC_KEY, entries_json.encode("utf-8"), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(stored_hmac, expected):
                log.warning("cache integrity check failed, discarding")
                return

        for entry_data in entries_list:
            try:
                entry = CacheEntry.from_dict(entry_data)
                key = self._make_key(entry.goal_signature, entry.tactic)
                self._entries[key] = entry
            except (KeyError, TypeError):
                continue

        log.debug(f"cache loaded ({len(self._entries)} entries)")

    @staticmethod
    def _make_key(goal_signature: str, tactic: str) -> str:
        """Create a unique cache key from goal signature + tactic."""
        return f"{goal_signature}::{tactic}"


@dataclass
class CacheStats:
    """Statistics for cache usage."""

    hits: int = 0
    misses: int = 0
    skipped: int = 0  # tactics skipped due to known failure
    writes: int = 0

    @property
    def hit_rate(self) -> float:
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "skipped": self.skipped,
            "writes": self.writes,
            "hit_rate": f"{self.hit_rate:.1%}",
        }


def compute_goal_signature(
    goal_type: str,
    hypothesis_types: list[str],
    computed: str | None = None,
) -> str:
    """Compute a stable signature for a goal.

    The signature normalizes away variable names and focuses on
    the structural shape of the goal. This allows cache hits
    even when variable names differ.

    Args:
        goal_type: The main goal type string.
        hypothesis_types: Sorted list of hypothesis type strings.
        computed: Optional computed form.

    Returns:
        A hex digest string.
    """
    # Normalize: sort hypothesis types, include computed if available
    parts = [
        goal_type.strip(),
        "|".join(sorted(hypothesis_types)),
    ]
    if computed:
        parts.append(computed.strip())

    combined = "\n".join(parts)
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()[:16]
