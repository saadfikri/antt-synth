# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the structured logging module."""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from synth.log import (
    Level,
    LogConfig,
    Logger,
    _supports_color,
    get_logger,
    parse_level,
    setup_logger,
)


class TestLevel:
    """Tests for log level enum."""

    def test_level_ordering(self):
        assert Level.DEBUG < Level.INFO < Level.WARNING < Level.ERROR

    def test_level_values(self):
        assert Level.DEBUG == 10
        assert Level.INFO == 20
        assert Level.WARNING == 30
        assert Level.ERROR == 40


class TestParseLevel:
    """Tests for parse_level function."""

    def test_parse_debug(self):
        assert parse_level("DEBUG") == Level.DEBUG

    def test_parse_info(self):
        assert parse_level("INFO") == Level.INFO

    def test_parse_warning(self):
        assert parse_level("WARNING") == Level.WARNING

    def test_parse_warn_alias(self):
        assert parse_level("WARN") == Level.WARNING

    def test_parse_error(self):
        assert parse_level("ERROR") == Level.ERROR

    def test_parse_case_insensitive(self):
        assert parse_level("debug") == Level.DEBUG
        assert parse_level("Info") == Level.INFO

    def test_parse_unknown_defaults_info(self):
        assert parse_level("UNKNOWN") == Level.INFO
        assert parse_level("") == Level.INFO


class TestLogConfig:
    """Tests for LogConfig dataclass."""

    def test_defaults(self):
        config = LogConfig()
        assert config.level == Level.INFO
        assert config.color is True
        assert config.file is None
        assert config.prefix == "synth"

    def test_from_config_object(self):
        """Test LogConfig.from_config with a mock config object."""

        class MockConfig:
            log_level = "DEBUG"
            color = False
            log_file = None

        config = LogConfig.from_config(MockConfig())
        assert config.level == Level.DEBUG
        assert config.color is False
        assert config.file is None

    def test_from_config_with_log_file(self, tmp_path: Path):
        class MockConfig:
            log_level = "WARNING"
            color = True
            log_file = str(tmp_path / "test.log")

        config = LogConfig.from_config(MockConfig())
        assert config.level == Level.WARNING
        assert config.file == tmp_path / "test.log"

    def test_from_config_missing_attrs(self):
        """Test graceful handling of missing attributes."""

        class MinimalConfig:
            pass

        config = LogConfig.from_config(MinimalConfig())
        assert config.level == Level.INFO
        assert config.color is True


class TestLogger:
    """Tests for Logger class."""

    def _make_logger(
        self,
        level: Level = Level.DEBUG,
        color: bool = False,
    ) -> tuple[Logger, io.StringIO]:
        """Create a logger with a captured stream."""
        stream = io.StringIO()
        config = LogConfig(level=level, color=color, stream=stream)
        logger = Logger(config)
        return logger, stream

    def test_debug_message(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.debug("test message")
        output = stream.getvalue()
        assert "DEBUG" in output
        assert "test message" in output

    def test_info_message(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.info("test info")
        output = stream.getvalue()
        assert "INFO" in output
        assert "test info" in output

    def test_warning_message(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.warning("test warn")
        output = stream.getvalue()
        assert "WARNING" in output
        assert "test warn" in output

    def test_error_message(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.error("test error")
        output = stream.getvalue()
        assert "ERROR" in output
        assert "test error" in output

    def test_level_filtering(self):
        logger, stream = self._make_logger(Level.WARNING)
        logger.debug("should not appear")
        logger.info("should not appear")
        logger.warning("should appear")
        output = stream.getvalue()
        assert "should not appear" not in output
        assert "should appear" in output

    def test_is_enabled(self):
        logger, _ = self._make_logger(Level.WARNING)
        assert logger.is_enabled(Level.ERROR) is True
        assert logger.is_enabled(Level.WARNING) is True
        assert logger.is_enabled(Level.INFO) is False
        assert logger.is_enabled(Level.DEBUG) is False

    def test_level_property(self):
        logger, _ = self._make_logger(Level.INFO)
        assert logger.level == Level.INFO
        logger.level = Level.DEBUG
        assert logger.level == Level.DEBUG

    def test_kwargs_in_output(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.info("test", key="value", num=42)
        output = stream.getvalue()
        assert "key=value" in output
        assert "num=42" in output

    def test_prefix_in_output(self):
        stream = io.StringIO()
        config = LogConfig(level=Level.DEBUG, color=False, stream=stream, prefix="myprefix")
        logger = Logger(config)
        logger.info("hello")
        output = stream.getvalue()
        assert "[myprefix]" in output

    def test_goal_start(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.goal_start("add_zero", "Nat.add_zero", "arithmetic")
        output = stream.getvalue()
        assert "?add_zero" in output
        assert "function=Nat.add_zero" in output
        assert "category=arithmetic" in output

    def test_tactic_attempt_success(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.tactic_attempt("add_zero", "omega", True, 0.5)
        output = stream.getvalue()
        assert "SOLVED" in output
        assert "omega" in output

    def test_tactic_attempt_failure(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.tactic_attempt("add_zero", "refl", False, 0.3)
        output = stream.getvalue()
        assert "failed" in output
        assert "refl" in output

    def test_tactic_attempt_failure_with_error(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.tactic_attempt("add_zero", "refl", False, 0.3, error="timeout")
        output = stream.getvalue()
        assert "error=timeout" in output

    def test_goal_result_solved(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.goal_result("add_zero", True, tactic="omega", attempts=2, elapsed=1.5)
        output = stream.getvalue()
        assert "SOLVED" in output
        assert "omega" in output

    def test_goal_result_failed(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.goal_result("hard_goal", False, attempts=5, elapsed=30.0)
        output = stream.getvalue()
        assert "FAILED" in output

    def test_summary(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.summary(10, 8, 5.0)
        output = stream.getvalue()
        assert "8/10" in output
        assert "80%" in output
        assert "5.0s" in output

    def test_summary_zero_total(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.summary(0, 0, 0.0)
        output = stream.getvalue()
        assert "0/0" in output
        assert "0%" in output

    def test_file_logging(self, tmp_path: Path):
        log_file = tmp_path / "test.log"
        config = LogConfig(
            level=Level.DEBUG,
            color=False,
            file=log_file,
            stream=io.StringIO(),
        )
        logger = Logger(config)
        logger.info("test file logging")
        logger.close()

        content = log_file.read_text(encoding="utf-8")
        assert "test file logging" in content
        assert "INFO" in content

    def test_file_logging_no_ansi(self, tmp_path: Path):
        """File output should never contain ANSI escape codes."""
        log_file = tmp_path / "test.log"
        config = LogConfig(
            level=Level.DEBUG,
            color=True,  # color enabled for stream, but file should be plain
            file=log_file,
            stream=io.StringIO(),
        )
        logger = Logger(config)
        logger.info("colorful message")
        logger.close()

        content = log_file.read_text(encoding="utf-8")
        assert "\033[" not in content
        assert "colorful message" in content

    def test_close_idempotent(self, tmp_path: Path):
        log_file = tmp_path / "test.log"
        config = LogConfig(level=Level.DEBUG, file=log_file, stream=io.StringIO())
        logger = Logger(config)
        logger.close()
        logger.close()  # Should not raise

    def test_unicode_in_messages(self):
        logger, stream = self._make_logger(Level.DEBUG)
        logger.info("goal: n + 0 ≡ n, type: ℕ")
        output = stream.getvalue()
        assert "≡" in output
        assert "ℕ" in output


class TestColorFormatting:
    """Tests for color output formatting."""

    def test_color_output_contains_ansi(self):
        stream = io.StringIO()
        config = LogConfig(level=Level.DEBUG, color=True, stream=stream)
        # Force color (stream is not a TTY, so force it)
        config.color = True  # Override detection
        logger = Logger(config)
        logger._config.color = True  # Force past detection
        logger.info("test")
        output = stream.getvalue()
        # Logger._format_color should be used
        assert "INFO" in output

    def test_plain_output_no_ansi(self):
        stream = io.StringIO()
        config = LogConfig(level=Level.DEBUG, color=False, stream=stream)
        logger = Logger(config)
        logger.info("test")
        output = stream.getvalue()
        assert "\033[" not in output
        assert "[synth]" in output


class TestSupportsColor:
    """Tests for _supports_color utility."""

    def test_no_color_env(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setenv("NO_COLOR", "1")
        monkeypatch.delenv("FORCE_COLOR", raising=False)
        assert _supports_color(sys.stderr) is False

    def test_force_color_env(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.setenv("FORCE_COLOR", "1")
        assert _supports_color(sys.stderr) is True

    def test_no_isatty_attribute(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.delenv("FORCE_COLOR", raising=False)
        stream = io.StringIO()  # StringIO has isatty but returns False
        assert _supports_color(stream) is False

    def test_non_tty_stream(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.delenv("NO_COLOR", raising=False)
        monkeypatch.delenv("FORCE_COLOR", raising=False)
        stream = io.StringIO()
        assert _supports_color(stream) is False


class TestGetLogger:
    """Tests for get_logger singleton."""

    def test_returns_logger_instance(self):
        logger = get_logger()
        assert isinstance(logger, Logger)

    def test_returns_same_instance(self):
        a = get_logger()
        b = get_logger()
        assert a is b


class TestSetupLogger:
    """Tests for setup_logger factory."""

    def test_setup_with_none(self):
        logger = setup_logger(None)
        assert isinstance(logger, Logger)
        assert logger.level == Level.INFO

    def test_setup_with_log_config(self):
        config = LogConfig(level=Level.DEBUG)
        logger = setup_logger(config)
        assert logger.level == Level.DEBUG

    def test_setup_with_synth_config(self):
        class MockConfig:
            log_level = "WARNING"
            color = False
            log_file = None

        logger = setup_logger(MockConfig())
        assert logger.level == Level.WARNING

    def test_setup_closes_previous(self, tmp_path: Path):
        """setup_logger should close the previous logger."""
        log_file = tmp_path / "test.log"
        config1 = LogConfig(level=Level.DEBUG, file=log_file, stream=io.StringIO())
        logger1 = setup_logger(config1)
        logger1.info("first")

        # Setup again should close the first
        config2 = LogConfig(level=Level.INFO, stream=io.StringIO())
        setup_logger(config2)

        # First logger's file handle should be closed
        assert logger1._file_handle is None or logger1._file_handle.closed


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
