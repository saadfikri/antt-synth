# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the file patcher."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest

from synth.patcher import Patch, cleanup_temp_files, patch_file, restore_backup


class TestPatchFile:
    """Tests for patch_file."""

    def test_single_patch(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("add_zero n = ?add_zero\n", encoding="utf-8")

        patches = [Patch(hole_name="add_zero", tactic="omega", line=1, function="add_zero")]
        result = patch_file(file, patches, backup=False)

        assert len(result.patches_applied) == 1
        assert file.read_text() == "add_zero n = omega\n"

    def test_multiple_patches(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text(
            "add_zero n = ?add_zero\nadd_comm a b = ?add_comm\n",
            encoding="utf-8",
        )

        patches = [
            Patch(hole_name="add_zero", tactic="omega", line=1, function="add_zero"),
            Patch(hole_name="add_comm", tactic="omega", line=2, function="add_comm"),
        ]
        result = patch_file(file, patches, backup=False)

        assert len(result.patches_applied) == 2
        content = file.read_text()
        assert "omega" in content
        assert "?add_zero" not in content
        assert "?add_comm" not in content

    def test_backup_created(self, tmp_path):
        file = tmp_path / "test.antt"
        original = "add_zero n = ?add_zero\n"
        file.write_text(original, encoding="utf-8")

        patches = [Patch(hole_name="add_zero", tactic="omega", line=1, function="add_zero")]
        result = patch_file(file, patches, backup=True)

        assert result.backup_path is not None
        assert result.backup_path.exists()
        assert result.backup_path.read_text() == original

    def test_no_backup(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("add_zero n = ?add_zero\n", encoding="utf-8")

        patches = [Patch(hole_name="add_zero", tactic="omega", line=1, function="add_zero")]
        result = patch_file(file, patches, backup=False)

        assert result.backup_path is None

    def test_dry_run(self, tmp_path):
        file = tmp_path / "test.antt"
        original = "add_zero n = ?add_zero\n"
        file.write_text(original, encoding="utf-8")

        patches = [Patch(hole_name="add_zero", tactic="omega", line=1, function="add_zero")]
        result = patch_file(file, patches, dry_run=True)

        # File should be unchanged
        assert file.read_text() == original
        # Result shows what would be patched (computed but not written)
        assert result.patched_content == "add_zero n = omega\n"
        assert result.backup_path is None

    def test_missing_hole(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("add_zero n = omega\n", encoding="utf-8")

        patches = [Patch(hole_name="nonexistent", tactic="omega", line=1, function="add_zero")]
        result = patch_file(file, patches, backup=False)

        assert len(result.patches_applied) == 0

    def test_preserves_other_content(self, tmp_path):
        file = tmp_path / "test.antt"
        content = """\
-- Some comments
from Prim.Native.Nat use ℕ
pub add_zero : (n : ℕ) → n + 0 ≡ n
add_zero n = ?add_zero
-- More comments
"""
        file.write_text(content, encoding="utf-8")

        patches = [Patch(hole_name="add_zero", tactic="omega", line=4, function="add_zero")]
        patch_file(file, patches, backup=False)

        result = file.read_text()
        assert "-- Some comments" in result
        assert "-- More comments" in result
        assert "from Prim.Native.Nat use ℕ" in result
        assert "add_zero n = omega" in result

    def test_no_partial_match(self, tmp_path):
        """Ensure ?add_zero_right is not matched by ?add_zero."""
        file = tmp_path / "test.antt"
        file.write_text("x = ?add_zero_right\ny = ?add_zero\n", encoding="utf-8")

        patches = [Patch(hole_name="add_zero", tactic="omega", line=2, function="add_zero")]
        patch_file(file, patches, backup=False)

        result = file.read_text()
        assert "?add_zero_right" in result  # not patched
        assert "y = omega" in result  # patched


class TestRestoreBackup:
    """Tests for backup restoration."""

    def test_restore_existing_backup(self, tmp_path):
        file = tmp_path / "test.antt"
        backup = tmp_path / "test.antt.bak"

        file.write_text("patched content", encoding="utf-8")
        backup.write_text("original content", encoding="utf-8")

        assert restore_backup(file) is True
        assert file.read_text() == "original content"

    def test_restore_no_backup(self, tmp_path):
        file = tmp_path / "test.antt"
        file.write_text("content", encoding="utf-8")

        assert restore_backup(file) is False


class TestCleanupTempFiles:
    """Tests for temp file cleanup."""

    def test_cleanup(self, tmp_path):
        (tmp_path / ".test_synth_abc.antt").touch()
        (tmp_path / ".other_synth_xyz.antt").touch()
        (tmp_path / "real_file.antt").touch()

        count = cleanup_temp_files(tmp_path)
        assert count == 2
        assert (tmp_path / "real_file.antt").exists()

    def test_cleanup_empty(self, tmp_path):
        count = cleanup_temp_files(tmp_path)
        assert count == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
