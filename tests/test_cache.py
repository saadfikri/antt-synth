# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the tactic cache."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from synth.cache import (
    _CACHE_HMAC_KEY,
    CACHE_VERSION,
    CacheEntry,
    CacheStats,
    TacticCache,
    compute_goal_signature,
)


class TestGoalSignature:
    """Tests for goal signature computation."""

    def test_same_goal_same_sig(self):
        sig1 = compute_goal_signature("n + 0 ≡ n", ["ℕ"])
        sig2 = compute_goal_signature("n + 0 ≡ n", ["ℕ"])
        assert sig1 == sig2

    def test_different_goal_different_sig(self):
        sig1 = compute_goal_signature("n + 0 ≡ n", ["ℕ"])
        sig2 = compute_goal_signature("a + b ≡ b + a", ["ℕ", "ℕ"])
        assert sig1 != sig2

    def test_hypothesis_order_independent(self):
        sig1 = compute_goal_signature("a + b ≡ b + a", ["ℕ", "Bool"])
        sig2 = compute_goal_signature("a + b ≡ b + a", ["Bool", "ℕ"])
        assert sig1 == sig2  # sorted internally

    def test_with_computed(self):
        sig1 = compute_goal_signature("n ≡ n", ["ℕ"], computed="◌≡◌ {A = ℕ} n n")
        sig2 = compute_goal_signature("n ≡ n", ["ℕ"])
        assert sig1 != sig2  # computed form changes signature

    def test_signature_is_hex(self):
        sig = compute_goal_signature("n + 0 ≡ n", ["ℕ"])
        assert len(sig) == 16
        assert all(c in "0123456789abcdef" for c in sig)


class TestCacheEntry:
    """Tests for CacheEntry serialization."""

    def test_to_dict(self):
        entry = CacheEntry(
            goal_signature="abc123",
            tactic="omega",
            success=True,
            timestamp=1000.0,
            hits=5,
        )
        d = entry.to_dict()
        assert d["sig"] == "abc123"
        assert d["tactic"] == "omega"
        assert d["success"] is True
        assert d["ts"] == 1000.0
        assert d["hits"] == 5

    def test_from_dict(self):
        d = {"sig": "abc123", "tactic": "omega", "success": True, "ts": 1000.0, "hits": 5}
        entry = CacheEntry.from_dict(d)
        assert entry.goal_signature == "abc123"
        assert entry.tactic == "omega"
        assert entry.success is True

    def test_roundtrip(self):
        entry = CacheEntry(goal_signature="test", tactic="refl", success=False)
        d = entry.to_dict()
        restored = CacheEntry.from_dict(d)
        assert restored.goal_signature == entry.goal_signature
        assert restored.tactic == entry.tactic
        assert restored.success == entry.success


class TestTacticCache:
    """Tests for the TacticCache."""

    def test_disabled_cache(self):
        cache = TacticCache(enabled=False)
        cache.record("sig", "omega", True)
        assert cache.lookup_success("sig") is None
        assert not cache.is_known_failure("sig", "omega")

    def test_record_and_lookup_success(self):
        cache = TacticCache(enabled=True)
        cache.record("sig1", "omega", True)

        assert cache.lookup_success("sig1") == "omega"
        assert cache.stats.hits == 1

    def test_lookup_miss(self):
        cache = TacticCache(enabled=True)
        assert cache.lookup_success("nonexistent") is None
        assert cache.stats.misses == 1

    def test_known_failure(self):
        cache = TacticCache(enabled=True)
        cache.record("sig1", "refl", False)

        assert cache.is_known_failure("sig1", "refl") is True
        assert cache.is_known_failure("sig1", "omega") is False
        assert cache.stats.skipped == 1

    def test_success_overwrites_failure(self):
        cache = TacticCache(enabled=True)
        cache.record("sig1", "omega", False)
        assert cache.is_known_failure("sig1", "omega") is True

        cache.record("sig1", "omega", True)
        assert not cache.is_known_failure("sig1", "omega")
        assert cache.lookup_success("sig1") == "omega"

    def test_save_and_load(self, tmp_path):
        cache_file = tmp_path / "test-cache.json"

        # Create and populate cache
        cache1 = TacticCache(cache_file=cache_file, enabled=True)
        cache1.record("sig1", "omega", True)
        cache1.record("sig2", "refl", False)
        cache1.save()

        assert cache_file.exists()

        # Load in new cache instance
        cache2 = TacticCache(cache_file=cache_file, enabled=True)
        assert cache2.size == 2
        assert cache2.lookup_success("sig1") == "omega"
        assert cache2.is_known_failure("sig2", "refl") is True

    def test_load_corrupted_file(self, tmp_path):
        cache_file = tmp_path / "corrupted.json"
        cache_file.write_text("not valid json", encoding="utf-8")

        cache = TacticCache(cache_file=cache_file, enabled=True)
        assert cache.size == 0  # gracefully ignored

    def test_load_wrong_version(self, tmp_path):
        cache_file = tmp_path / "old-version.json"
        cache_file.write_text(
            json.dumps({"version": 999, "entries": []}),
            encoding="utf-8",
        )

        cache = TacticCache(cache_file=cache_file, enabled=True)
        assert cache.size == 0  # version mismatch, ignored

    def test_clear(self):
        cache = TacticCache(enabled=True)
        cache.record("sig1", "omega", True)
        assert cache.size == 1

        cache.clear()
        assert cache.size == 0

    def test_hit_count_increments(self):
        cache = TacticCache(enabled=True)
        cache.record("sig1", "omega", True)

        cache.lookup_success("sig1")
        cache.lookup_success("sig1")
        cache.lookup_success("sig1")

        assert cache.stats.hits == 3


class TestCacheStats:
    """Tests for CacheStats."""

    def test_hit_rate_empty(self):
        stats = CacheStats()
        assert stats.hit_rate == 0.0

    def test_hit_rate(self):
        stats = CacheStats(hits=3, misses=7)
        assert stats.hit_rate == pytest.approx(0.3)

    def test_to_dict(self):
        stats = CacheStats(hits=5, misses=5, skipped=2, writes=10)
        d = stats.to_dict()
        assert d["hits"] == 5
        assert d["misses"] == 5
        assert d["skipped"] == 2
        assert d["writes"] == 10
        assert d["hit_rate"] == "50.0%"


class TestCacheIntegrity:
    """Tests for HMAC cache integrity verification."""

    def test_save_includes_hmac(self, tmp_path):
        cache_file = tmp_path / "cache.json"
        cache = TacticCache(cache_file=cache_file, enabled=True)
        cache.record("sig1", "omega", True)
        cache.save()

        data = json.loads(cache_file.read_text(encoding="utf-8"))
        assert "hmac" in data
        assert isinstance(data["hmac"], str)
        assert len(data["hmac"]) == 64  # SHA-256 hex digest

    def test_valid_hmac_loads(self, tmp_path):
        cache_file = tmp_path / "cache.json"

        # Save with valid HMAC
        cache1 = TacticCache(cache_file=cache_file, enabled=True)
        cache1.record("sig1", "omega", True)
        cache1.save()

        # Load should succeed
        cache2 = TacticCache(cache_file=cache_file, enabled=True)
        assert cache2.size == 1
        assert cache2.lookup_success("sig1") == "omega"

    def test_tampered_entries_rejected(self, tmp_path):
        cache_file = tmp_path / "cache.json"

        # Save with valid HMAC
        cache1 = TacticCache(cache_file=cache_file, enabled=True)
        cache1.record("sig1", "omega", True)
        cache1.save()

        # Tamper with entries (change tactic name)
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        data["entries"][0]["tactic"] = "INJECTED_TACTIC"
        cache_file.write_text(json.dumps(data), encoding="utf-8")

        # Load should reject tampered cache
        cache2 = TacticCache(cache_file=cache_file, enabled=True)
        assert cache2.size == 0

    def test_tampered_hmac_rejected(self, tmp_path):
        cache_file = tmp_path / "cache.json"

        # Save with valid HMAC
        cache1 = TacticCache(cache_file=cache_file, enabled=True)
        cache1.record("sig1", "omega", True)
        cache1.save()

        # Replace HMAC with garbage
        data = json.loads(cache_file.read_text(encoding="utf-8"))
        data["hmac"] = "0" * 64
        cache_file.write_text(json.dumps(data), encoding="utf-8")

        # Load should reject
        cache2 = TacticCache(cache_file=cache_file, enabled=True)
        assert cache2.size == 0

    def test_missing_hmac_still_loads(self, tmp_path):
        """V1 caches without HMAC should still load (backward compat)."""
        cache_file = tmp_path / "cache.json"

        # Write a v2 cache without HMAC field (simulates edge case)
        data = {
            "version": CACHE_VERSION,
            "entries": [
                {"sig": "sig1", "tactic": "omega", "success": True, "ts": 0.0, "hits": 0}
            ],
        }
        cache_file.write_text(json.dumps(data), encoding="utf-8")

        # Should still load (hmac field absent = no verification)
        cache = TacticCache(cache_file=cache_file, enabled=True)
        assert cache.size == 1

    def test_cache_key_is_bytes(self):
        assert isinstance(_CACHE_HMAC_KEY, bytes)
        assert len(_CACHE_HMAC_KEY) == 32  # SHA-256 output


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
