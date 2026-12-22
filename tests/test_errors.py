# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for error types and resilience utilities."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from synth.errors import (
    AnttBinaryNotFoundError,
    AnttCheckError,
    FileRestoreError,
    ParseError,
    SynthError,
    TacticTimeoutError,
    _restore_registry,
    _signal_handler,
    register_file_restore,
    safe_file_modify,
    unregister_file_restore,
)


class TestErrorTypes:
    """Tests for structured error types."""

    def test_synth_error(self):
        err = SynthError("test error", context={"key": "value"})
        assert str(err) == "test error"
        assert err.context == {"key": "value"}

    def test_synth_error_no_context(self):
        err = SynthError("test")
        assert err.context == {}

    def test_antt_binary_not_found(self):
        err = AnttBinaryNotFoundError("/custom/antt")
        assert "/custom/antt" in str(err)
        assert err.context["binary"] == "/custom/antt"

    def test_antt_check_error(self):
        err = AnttCheckError(Path("test.antt"), 1, "type error")
        assert "test.antt" in str(err)
        assert err.context["exit_code"] == 1

    def test_tactic_timeout(self):
        err = TacticTimeoutError("add_zero", "omega", 30.0)
        assert "omega" in str(err)
        assert "add_zero" in str(err)
        assert err.context["timeout"] == 30.0

    def test_file_restore_error(self):
        err = FileRestoreError(Path("test.antt"), "permission denied")
        assert "test.antt" in str(err)

    def test_parse_error(self):
        err = ParseError("unexpected format", "some output text")
        assert "unexpected format" in str(err)
        assert err.context["output"] == "some output text"

    def test_all_are_synth_errors(self):
        errors = [
            AnttBinaryNotFoundError("antt"),
            AnttCheckError(Path("f"), 1, "err"),
            TacticTimeoutError("g", "t", 1.0),
            FileRestoreError(Path("f"), "r"),
            ParseError("m", "o"),
        ]
        for err in errors:
            assert isinstance(err, SynthError)
            assert isinstance(err, Exception)


class TestFileRestoreRegistry:
    """Tests for file restore registry."""

    def setup_method(self):
        _restore_registry.clear()

    def test_register_and_unregister(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("original", encoding="utf-8")

        register_file_restore("test", file, "original")
        assert "test" in _restore_registry

        unregister_file_restore("test")
        assert "test" not in _restore_registry

    def test_unregister_nonexistent(self):
        # Should not raise
        unregister_file_restore("nonexistent")


class TestSafeFileModify:
    """Tests for the safe_file_modify context manager."""

    def test_restores_on_normal_exit(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("original content", encoding="utf-8")

        with safe_file_modify(file) as (original, write):
            assert original == "original content"
            write("modified content")
            assert file.read_text() == "modified content"

        # After exiting, file should be restored
        assert file.read_text() == "original content"

    def test_restores_on_exception(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("original content", encoding="utf-8")

        with pytest.raises(ValueError), safe_file_modify(file) as (_original, write):
            write("bad content")
            raise ValueError("test error")

        assert file.read_text() == "original content"

    def test_unregisters_on_exit(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("content", encoding="utf-8")

        key = str(file.resolve())

        with safe_file_modify(file) as (_, _):
            assert key in _restore_registry

        assert key not in _restore_registry


class TestSignalHandler:
    """Tests for the signal handler (file restoration on SIGINT/SIGTERM)."""

    def setup_method(self):
        _restore_registry.clear()

    def test_restores_single_file(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("original", encoding="utf-8")

        # Simulate: file was modified, registered for restore
        register_file_restore("test", file, "original")
        file.write_text("modified", encoding="utf-8")

        # Signal handler should restore and exit
        with pytest.raises(SystemExit) as exc_info:
            _signal_handler(2, None)  # SIGINT = 2

        assert file.read_text(encoding="utf-8") == "original"
        assert exc_info.value.code == 130  # 128 + 2

    def test_restores_multiple_files(self, tmp_path):
        file1 = tmp_path / "a.antt"
        file2 = tmp_path / "b.antt"
        file1.write_text("orig1", encoding="utf-8")
        file2.write_text("orig2", encoding="utf-8")

        register_file_restore("f1", file1, "orig1")
        register_file_restore("f2", file2, "orig2")
        file1.write_text("modified1", encoding="utf-8")
        file2.write_text("modified2", encoding="utf-8")

        with pytest.raises(SystemExit):
            _signal_handler(15, None)  # SIGTERM = 15

        assert file1.read_text(encoding="utf-8") == "orig1"
        assert file2.read_text(encoding="utf-8") == "orig2"

    def test_clears_registry_after_restore(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("original", encoding="utf-8")

        register_file_restore("test", file, "original")

        with pytest.raises(SystemExit):
            _signal_handler(2, None)

        assert len(_restore_registry) == 0

    def test_handles_oserror_gracefully(self, tmp_path):
        """Signal handler should not crash if file can't be restored."""
        # Register a file that won't exist when restore is attempted
        fake_file = tmp_path / "nonexistent_dir" / "test.antt"
        register_file_restore("test", fake_file, "content")

        with pytest.raises(SystemExit) as exc_info:
            _signal_handler(2, None)

        assert exc_info.value.code == 130

    def test_sigterm_exit_code(self, tmp_path):
        with pytest.raises(SystemExit) as exc_info:
            _signal_handler(15, None)

        assert exc_info.value.code == 143  # 128 + 15

    def test_empty_registry(self):
        """Signal handler with no registered files."""
        with pytest.raises(SystemExit) as exc_info:
            _signal_handler(2, None)

        assert exc_info.value.code == 130


class TestSafeFileModifyEdgeCases:
    """Additional edge cases for safe_file_modify."""

    def test_unicode_content(self, tmp_path):
        file = tmp_path / "test.antt"
        original = "-- goal: n + 0 ≡ n\n-- type: ℕ → ℕ\n"
        file.write_text(original, encoding="utf-8")

        with safe_file_modify(file) as (content, write):
            assert content == original
            write("patched: ω")

        assert file.read_text(encoding="utf-8") == original

    def test_empty_file(self, tmp_path):
        file = tmp_path / "empty.antt"
        file.write_text("", encoding="utf-8")

        with safe_file_modify(file) as (content, write):
            assert content == ""
            write("some content")

        assert file.read_text(encoding="utf-8") == ""

    def test_multiple_writes(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("original", encoding="utf-8")

        with safe_file_modify(file) as (_, write):
            write("first")
            write("second")
            write("third")

        assert file.read_text(encoding="utf-8") == "original"

    def test_nested_context_managers(self, tmp_path):
        """Two different files can be managed concurrently."""
        file1 = tmp_path / "a.antt"
        file2 = tmp_path / "b.antt"
        file1.write_text("orig1", encoding="utf-8")
        file2.write_text("orig2", encoding="utf-8")

        with safe_file_modify(file1) as (_, write1):
            write1("mod1")
            with safe_file_modify(file2) as (_, write2):
                write2("mod2")
                assert file1.read_text(encoding="utf-8") == "mod1"
                assert file2.read_text(encoding="utf-8") == "mod2"
            assert file2.read_text(encoding="utf-8") == "orig2"
        assert file1.read_text(encoding="utf-8") == "orig1"


class TestParseErrorContext:
    """Tests for ParseError truncation."""

    def test_long_output_truncated(self):
        long_output = "x" * 1000
        err = ParseError("test", long_output)
        # Context output should be truncated to 500 chars
        assert len(err.context["output"]) == 500

    def test_short_output_preserved(self):
        err = ParseError("test", "short")
        assert err.context["output"] == "short"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
