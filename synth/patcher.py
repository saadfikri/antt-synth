# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Patch .antt files by replacing ?holes with tactics."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Patch:
    """A single patch: replace ?hole with a tactic."""

    hole_name: str  # e.g. "add_zero"
    tactic: str  # e.g. "omega"
    line: int  # 1-based line number where the hole is
    function: str  # the function this hole belongs to


@dataclass
class PatchResult:
    """Result of patching a file."""

    file: Path
    patches_applied: list[Patch]
    original_content: str
    patched_content: str
    backup_path: Path | None = None


def patch_file(
    file: Path,
    patches: list[Patch],
    backup: bool = True,
    dry_run: bool = False,
) -> PatchResult:
    """Apply patches to an .antt file.

    Each patch replaces a ?hole_name with the corresponding tactic.

    Args:
        file: Path to the .antt file.
        patches: List of Patch objects to apply.
        backup: Whether to create a .bak backup before modifying.
        dry_run: If True, compute the patch but don't write to disk.

    Returns:
        PatchResult with original and patched content.
    """
    original = file.read_text(encoding="utf-8")
    patched = original
    applied: list[Patch] = []

    for patch in patches:
        # Replace ?hole_name with the tactic
        # We use a word-boundary-aware replacement to avoid partial matches
        pattern = re.compile(r"\?" + re.escape(patch.hole_name) + r"(?!\w)")
        new_patched = pattern.sub(patch.tactic, patched, count=1)

        if new_patched != patched:
            patched = new_patched
            applied.append(patch)

    result = PatchResult(
        file=file,
        patches_applied=applied,
        original_content=original,
        patched_content=patched,
    )

    if not dry_run and applied:
        if backup:
            backup_path = file.with_suffix(file.suffix + ".bak")
            shutil.copy2(file, backup_path)
            result.backup_path = backup_path

        file.write_text(patched, encoding="utf-8")

    return result


def patch_to_temp(
    file: Path,
    hole_name: str,
    tactic: str,
) -> Path:
    """Create a temporary copy of file with one hole replaced by a tactic.

    This is used for trying tactics one at a time without modifying the
    original file.

    Args:
        file: Path to the original .antt file.
        hole_name: Name of the hole to replace (without ?).
        tactic: The tactic to substitute.

    Returns:
        Path to the temporary file.
    """
    import tempfile

    original = file.read_text(encoding="utf-8")
    pattern = re.compile(r"\?" + re.escape(hole_name) + r"(?!\w)")
    patched = pattern.sub(tactic, original, count=1)

    # Write to a temp file in the same directory (so antt-project.json is found)
    temp_dir = file.parent
    # Use the original filename as prefix for clarity
    stem = file.stem
    fd, temp_path = tempfile.mkstemp(
        suffix=".antt",
        prefix=f".{stem}_synth_",
        dir=temp_dir,
    )
    with open(fd, "w", encoding="utf-8") as f:
        f.write(patched)

    return Path(temp_path)


def restore_backup(file: Path) -> bool:
    """Restore a file from its .bak backup.

    Returns:
        True if backup was found and restored, False otherwise.
    """
    backup_path = file.with_suffix(file.suffix + ".bak")
    if backup_path.exists():
        shutil.copy2(backup_path, file)
        return True
    return False


def cleanup_temp_files(directory: Path) -> int:
    """Remove temporary synthesis files from a directory.

    Returns:
        Number of files removed.
    """
    count = 0
    for f in directory.glob(".*_synth_*.antt"):
        f.unlink()
        count += 1
    return count
