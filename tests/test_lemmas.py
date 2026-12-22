# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Unit tests for the lemma discovery module."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pathlib import Path

from synth.lemmas import (
    FileContext,
    ImportedName,
    LocalDecl,
    build_file_context,
    find_relevant_lemmas,
    parse_imports,
    parse_local_decls,
)

# --- parse_imports ---

class TestParseImports:
    def test_basic_import(self):
        content = "from Prim.Native.Nat use suc, zero, ℕ"
        result = parse_imports(content)
        assert len(result) == 3
        assert result[0] == ImportedName(name="suc", module="Prim.Native.Nat")
        assert result[1] == ImportedName(name="zero", module="Prim.Native.Nat")
        assert result[2] == ImportedName(name="ℕ", module="Prim.Native.Nat")

    def test_operator_imports(self):
        content = "from Prim.Native.Nat use ◌+◌, ◌*◌, ◌<◌"
        result = parse_imports(content)
        assert len(result) == 3
        for imp in result:
            assert imp.is_operator is True

    def test_mixed_import(self):
        content = "from Prim.Native.Nat use suc, ◌+◌, zero"
        result = parse_imports(content)
        assert len(result) == 3
        assert result[0].is_operator is False
        assert result[1].is_operator is True
        assert result[2].is_operator is False

    def test_multiple_imports(self):
        content = """\
from Prim.Native.Nat use suc, zero
from std.Path use refl, ◌≡◌
from std.List use List, []
"""
        result = parse_imports(content)
        assert len(result) == 6
        modules = {imp.module for imp in result}
        assert modules == {"Prim.Native.Nat", "std.Path", "std.List"}

    def test_no_imports(self):
        content = "-- just a comment\npub foo : ℕ → ℕ\n"
        result = parse_imports(content)
        assert result == []

    def test_whitespace_in_names(self):
        content = "from std.Path use refl , sym , ◌≡◌"
        result = parse_imports(content)
        assert len(result) == 3
        assert result[0].name == "refl"
        assert result[1].name == "sym"


# --- parse_local_decls ---

class TestParseLocalDecls:
    def test_pub_decl(self):
        content = "pub add_zero : (n : ℕ) → n + 0 ≡ n\nadd_zero n = omega\n"
        result = parse_local_decls(content)
        assert len(result) == 1
        assert result[0].name == "add_zero"
        assert result[0].is_pub is True
        assert "ℕ" in result[0].type_sig
        assert result[0].line == 1

    def test_private_decl(self):
        content = "helper : ℕ → ℕ\nhelper n = n\n"
        result = parse_local_decls(content)
        assert len(result) == 1
        assert result[0].name == "helper"
        assert result[0].is_pub is False

    def test_multiple_decls(self):
        content = """\
pub add_zero : (n : ℕ) → n + 0 ≡ n
add_zero n = omega

pub add_comm : (a b : ℕ) → a + b ≡ b + a
add_comm a b = omega
"""
        result = parse_local_decls(content)
        assert len(result) == 2
        assert result[0].name == "add_zero"
        assert result[1].name == "add_comm"

    def test_skips_comments(self):
        content = """\
-- this is a comment
pub real_decl : ℕ → ℕ
"""
        result = parse_local_decls(content)
        assert len(result) == 1
        assert result[0].name == "real_decl"

    def test_skips_indented_lines(self):
        content = """\
pub outer : ℕ → ℕ
  inner : ℕ
"""
        result = parse_local_decls(content)
        assert len(result) == 1
        assert result[0].name == "outer"

    def test_skips_import_lines(self):
        content = """\
from std.Path use refl
pub my_lemma : ℕ ≡ ℕ
"""
        result = parse_local_decls(content)
        assert len(result) == 1
        assert result[0].name == "my_lemma"

    def test_no_duplicates(self):
        content = """\
pub foo : ℕ → ℕ
foo n = n
pub foo : ℕ → ℕ
"""
        result = parse_local_decls(content)
        assert len(result) == 1


# --- FileContext ---

class TestFileContext:
    def _make_context(self):
        return FileContext(
            file=Path("test.antt"),
            imports=[
                ImportedName(name="suc", module="Prim.Native.Nat"),
                ImportedName(name="◌+◌", module="Prim.Native.Nat", is_operator=True),
                ImportedName(name="refl", module="std.Path"),
                ImportedName(name="add_comm", module="std.Nat.Props"),
            ],
            local_decls=[
                LocalDecl(name="my_lemma", line=5, type_sig="ℕ → ℕ ≡ ℕ", is_pub=True),
                LocalDecl(name="helper", line=10, type_sig="ℕ → ℕ", is_pub=False),
            ],
        )

    def test_all_names_excludes_operators(self):
        ctx = self._make_context()
        names = ctx.all_names
        assert "suc" in names
        assert "refl" in names
        assert "add_comm" in names
        assert "my_lemma" in names
        assert "helper" in names
        assert "◌+◌" not in names

    def test_lemma_names(self):
        ctx = self._make_context()
        lemmas = ctx.lemma_names
        # Short names and capitalized types are filtered
        assert "add_comm" in lemmas
        assert "my_lemma" in lemmas
        assert "helper" in lemmas
        # suc is 3 chars, lowercase, no underscore — passes
        assert "suc" in lemmas

    def test_names_matching(self):
        ctx = self._make_context()
        matches = ctx.names_matching("add")
        assert "add_comm" in matches

    def test_equality_hypotheses_names(self):
        ctx = self._make_context()
        eq_names = ctx.equality_hypotheses_names()
        assert "my_lemma" in eq_names  # type_sig contains ≡


# --- build_file_context ---

class TestBuildFileContext:
    def test_builds_from_file(self, tmp_path):
        content = """\
from Prim.Native.Nat use suc, zero, ℕ, ◌+◌
from std.Path use refl, ◌≡◌

pub add_zero : (n : ℕ) → n + 0 ≡ n
add_zero n = omega
"""
        f = tmp_path / "test.antt"
        f.write_text(content, encoding="utf-8")
        ctx = build_file_context(f)
        assert len(ctx.imports) == 6
        assert len(ctx.local_decls) == 1
        assert ctx.local_decls[0].name == "add_zero"

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.antt"
        f.write_text("", encoding="utf-8")
        ctx = build_file_context(f)
        assert ctx.imports == []
        assert ctx.local_decls == []


# --- find_relevant_lemmas ---

class TestFindRelevantLemmas:
    def test_finds_relevant_by_name(self):
        ctx = FileContext(
            file=Path("test.antt"),
            imports=[
                ImportedName(name="add_comm", module="std.Nat"),
                ImportedName(name="add_assoc", module="std.Nat"),
                ImportedName(name="mul_comm", module="std.Nat"),
            ],
            local_decls=[],
        )
        result = find_relevant_lemmas(ctx, "a + b ≡ b + a", [])
        # add_comm and add_assoc should score high (contain "add")
        assert len(result) >= 2
        # add_comm should be most relevant (matches "comm" and "add")
        assert result[0] == "add_comm"

    def test_no_relevant_lemmas(self):
        ctx = FileContext(
            file=Path("test.antt"),
            imports=[
                ImportedName(name="List", module="std.List"),
            ],
            local_decls=[],
        )
        result = find_relevant_lemmas(ctx, "a + b ≡ b + a", [])
        # List is not a lemma name (starts with uppercase)
        assert result == []

    def test_uses_hypothesis_types(self):
        ctx = FileContext(
            file=Path("test.antt"),
            imports=[
                ImportedName(name="le_trans", module="std.Nat"),
                ImportedName(name="add_comm", module="std.Nat"),
            ],
            local_decls=[],
        )
        result = find_relevant_lemmas(ctx, "a ≤ c", ["a ≤ b", "b ≤ c"])
        # le_trans should be relevant due to ≤ in hypotheses
        assert "le_trans" in result

    def test_local_decls_included(self):
        ctx = FileContext(
            file=Path("test.antt"),
            imports=[],
            local_decls=[
                LocalDecl(name="my_add_lemma", line=1, type_sig="ℕ → ℕ", is_pub=True),
            ],
        )
        # Use a goal that produces keywords matching the lemma name
        # "my_add_lemma" contains "add" and "lemma" — goal should mention "add"
        result = find_relevant_lemmas(ctx, "add x y ≡ add y x", [])
        assert "my_add_lemma" in result

    def test_prioritizes_exact_match(self):
        ctx = FileContext(
            file=Path("test.antt"),
            imports=[
                ImportedName(name="foo", module="m"),
                ImportedName(name="add_comm", module="m"),
            ],
            local_decls=[],
        )
        result = find_relevant_lemmas(ctx, "add_comm a b", [])
        # add_comm appears directly in goal — should be first
        assert result[0] == "add_comm"


if __name__ == "__main__":
    import pytest
    pytest.main([__file__, "-v"])
