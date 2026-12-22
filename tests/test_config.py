# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the configuration system."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from synth.config import (
    CONFIG_FILENAME,
    ENV_PREFIX,
    SynthConfig,
    _apply_env_config,
    load_config,
    merge_cli_args,
)


class TestSynthConfig:
    """Tests for SynthConfig defaults and serialization."""

    def test_defaults(self):
        config = SynthConfig()
        assert config.antt_binary == "antt"
        assert config.timeout_per_tactic == 30.0
        assert config.timeout_total == 600.0
        assert config.max_parallel == 1
        assert config.enabled_tactics is None
        assert config.max_tactics_per_goal == 7
        assert config.backup is True
        assert config.dry_run is False
        assert config.report_format == "text"
        assert config.log_level == "INFO"
        assert config.color is True
        assert config.cache_enabled is True

    def test_to_dict(self):
        config = SynthConfig()
        d = config.to_dict()
        assert d["antt_binary"] == "antt"
        assert d["timeout_per_tactic"] == 30.0
        assert d["config_path"] is None
        assert isinstance(d, dict)

    def test_to_dict_with_config_path(self):
        config = SynthConfig(config_path=Path("/tmp/test.toml"))
        d = config.to_dict()
        assert d["config_path"] == "/tmp/test.toml"


class TestLoadConfig:
    """Tests for config file loading."""

    def test_load_defaults_no_file(self, tmp_path):
        config = load_config(search_dir=tmp_path)
        assert config.antt_binary == "antt"
        assert config.config_path is None

    def test_load_from_toml(self, tmp_path):
        toml_content = """\
[synth]
antt_binary = "/custom/antt"
timeout_per_tactic = 15
backup = false

[tactics]
enabled = ["refl", "omega"]
max_per_goal = 3

[report]
format = "json"

[logging]
level = "DEBUG"
color = false

[cache]
enabled = false
"""
        config_file = tmp_path / CONFIG_FILENAME
        config_file.write_text(toml_content, encoding="utf-8")

        config = load_config(search_dir=tmp_path)
        assert config.antt_binary == "/custom/antt"
        assert config.timeout_per_tactic == 15.0
        assert config.backup is False
        assert config.enabled_tactics == ["refl", "omega"]
        assert config.max_tactics_per_goal == 3
        assert config.report_format == "json"
        assert config.log_level == "DEBUG"
        assert config.color is False
        assert config.cache_enabled is False
        assert config.config_path == config_file

    def test_load_explicit_path(self, tmp_path):
        config_file = tmp_path / "custom.toml"
        config_file.write_text('[synth]\nantt_binary = "custom"\n', encoding="utf-8")

        config = load_config(config_path=config_file)
        assert config.antt_binary == "custom"

    def test_load_missing_file(self, tmp_path):
        config = load_config(config_path=tmp_path / "nonexistent.toml")
        # Should fall back to defaults
        assert config.antt_binary == "antt"


class TestEnvConfig:
    """Tests for environment variable configuration."""

    def test_env_binary(self, monkeypatch):
        monkeypatch.setenv(f"{ENV_PREFIX}BINARY", "/env/antt")
        config = SynthConfig()
        _apply_env_config(config)
        assert config.antt_binary == "/env/antt"

    def test_env_timeout(self, monkeypatch):
        monkeypatch.setenv(f"{ENV_PREFIX}TIMEOUT", "42.5")
        config = SynthConfig()
        _apply_env_config(config)
        assert config.timeout_per_tactic == 42.5

    def test_env_tactics(self, monkeypatch):
        monkeypatch.setenv(f"{ENV_PREFIX}TACTICS", "refl,omega,grind")
        config = SynthConfig()
        _apply_env_config(config)
        assert config.enabled_tactics == ["refl", "omega", "grind"]

    def test_env_bool_true(self, monkeypatch):
        monkeypatch.setenv(f"{ENV_PREFIX}BACKUP", "true")
        config = SynthConfig(backup=False)
        _apply_env_config(config)
        assert config.backup is True

    def test_env_bool_false(self, monkeypatch):
        monkeypatch.setenv(f"{ENV_PREFIX}BACKUP", "0")
        config = SynthConfig()
        _apply_env_config(config)
        assert config.backup is False

    def test_env_log_level(self, monkeypatch):
        monkeypatch.setenv(f"{ENV_PREFIX}LOG_LEVEL", "debug")
        config = SynthConfig()
        _apply_env_config(config)
        assert config.log_level == "debug"

    def test_env_invalid_int(self, monkeypatch):
        monkeypatch.setenv(f"{ENV_PREFIX}PARALLEL", "not_a_number")
        config = SynthConfig()
        _apply_env_config(config)
        assert config.max_parallel == 1  # unchanged


class TestMergeCliArgs:
    """Tests for CLI argument merging."""

    def test_merge_antt(self):
        config = SynthConfig()

        class Args:
            antt = "/cli/antt"
            timeout = 30.0
            parallel = 1
            tactics = None
            verbose = False
            quiet = False

        result = merge_cli_args(config, Args())
        assert result.antt_binary == "/cli/antt"

    def test_merge_verbose(self):
        config = SynthConfig()

        class Args:
            antt = "antt"
            timeout = 30.0
            parallel = 1
            tactics = None
            verbose = True
            quiet = False

        result = merge_cli_args(config, Args())
        assert result.log_level == "DEBUG"

    def test_merge_quiet(self):
        config = SynthConfig()

        class Args:
            antt = "antt"
            timeout = 30.0
            parallel = 1
            tactics = None
            verbose = False
            quiet = True

        result = merge_cli_args(config, Args())
        assert result.log_level == "ERROR"

    def test_merge_tactics(self):
        config = SynthConfig()

        class Args:
            antt = "antt"
            timeout = 30.0
            parallel = 1
            tactics = "refl,omega"
            verbose = False
            quiet = False

        result = merge_cli_args(config, Args())
        assert result.enabled_tactics == ["refl", "omega"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
