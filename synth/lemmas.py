# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Lemma discovery and import analysis for AnTT files.

Parses `from Module.Path use name1, name2, ...` import statements
in .antt files and builds a database of available names. This is used
by the tactic generator to construct parameterized tactics like
`grind (lemma1, lemma2)` or `rw h refl`.

Also extracts locally defined declarations (pub/private) that can be
referenced as hints for `grind`, `simp`, or `rw`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ImportedName:
    """A single name imported from an AnTT module."""

    name: str
    module: str
    is_operator: bool = False  # e.g. ◌+◌ is an operator

    def __repr__(self) -> str:
        return f"ImportedName({self.name!r}, from={self.module!r})"


@dataclass(frozen=True)
class LocalDecl:
    """A locally declared lemma/function in the same file."""

    name: str
    line: int
    type_sig: str  # The type signature string
    is_pub: bool = False

    def __repr__(self) -> str:
        return f"LocalDecl({self.name!r}, line={self.line})"


@dataclass
class FileContext:
    """Full context for a single .antt file.

    Contains all imports and local declarations that can serve
    as tactic hints.
    """

    file: Path
    imports: list[ImportedName] = field(default_factory=list)
    local_decls: list[LocalDecl] = field(default_factory=list)

    @property
    def all_names(self) -> list[str]:
        """All available names (imports + local declarations)."""
        names: list[str] = []
        for imp in self.imports:
            if not imp.is_operator:
                names.append(imp.name)
        for decl in self.local_decls:
            names.append(decl.name)
        return names

    @property
    def lemma_names(self) -> list[str]:
        """Names that are likely lemmas (non-operator imports + local decls)."""
        return [n for n in self.all_names if _is_lemma_name(n)]

    def names_matching(self, pattern: str) -> list[str]:
        """Return names matching a substring pattern (case-insensitive)."""
        p = pattern.lower()
        return [n for n in self.all_names if p in n.lower()]

    def equality_hypotheses_names(self) -> list[str]:
        """Return local decl names whose type contains ≡ (potential rw hints)."""
        return [d.name for d in self.local_decls if "≡" in d.type_sig]


# Regex patterns for parsing .antt files

# from Module.Path use name1, name2, ...
_IMPORT_RE = re.compile(
    r"^from\s+([\w.]+)\s+use\s+(.+)$",
    re.MULTILINE,
)

# pub name : type
_PUB_DECL_RE = re.compile(
    r"^pub\s+(\w[\w\-]*)\s*:\s*(.+)$",
    re.MULTILINE,
)

# name : type (private declaration)
_PRIV_DECL_RE = re.compile(
    r"^(\w[\w\-]*)\s*:\s*(.+)$",
    re.MULTILINE,
)

# Operator names like ◌+◌, ◌≡◌, etc.
_OPERATOR_RE = re.compile(r"^◌.+◌$")


def parse_imports(content: str) -> list[ImportedName]:
    """Parse all import statements from .antt file content.

    Handles:
        from Prim.Native.Nat use suc, zero, ℕ, ◌+◌, ◌*◌
        from std.Path use refl, ◌≡◌
        from std.List use List, [], ◌∷◌

    Args:
        content: Full text of a .antt file.

    Returns:
        List of ImportedName objects.
    """
    results: list[ImportedName] = []

    for m in _IMPORT_RE.finditer(content):
        module = m.group(1)
        names_str = m.group(2)

        for name_raw in names_str.split(","):
            name = name_raw.strip()
            if not name:
                continue
            is_op = bool(_OPERATOR_RE.match(name))
            results.append(ImportedName(name=name, module=module, is_operator=is_op))

    return results


def parse_local_decls(content: str) -> list[LocalDecl]:
    """Parse locally declared functions/lemmas from .antt file content.

    Extracts both `pub name : type` and `name : type` declarations.
    Skips comment lines and hypotheses (indented lines).

    Args:
        content: Full text of a .antt file.

    Returns:
        List of LocalDecl objects.
    """
    results: list[LocalDecl] = []
    seen_names: set[str] = set()

    for line_no, line in enumerate(content.splitlines(), 1):
        # Skip comments and indented lines
        if line.startswith("--") or line.startswith("  ") or line.startswith("\t"):
            continue
        # Skip import lines
        if line.startswith("from "):
            continue

        # Try pub declaration
        m = _PUB_DECL_RE.match(line)
        if m:
            name = m.group(1)
            if name not in seen_names:
                seen_names.add(name)
                results.append(LocalDecl(
                    name=name,
                    line=line_no,
                    type_sig=m.group(2).strip(),
                    is_pub=True,
                ))
            continue

        # Try private declaration (must have : and not be a definition line)
        m = _PRIV_DECL_RE.match(line)
        if m and "=" not in line.split(":")[0]:
            name = m.group(1)
            if name not in seen_names and not name.startswith("--"):
                seen_names.add(name)
                results.append(LocalDecl(
                    name=name,
                    line=line_no,
                    type_sig=m.group(2).strip(),
                    is_pub=False,
                ))

    return results


def build_file_context(file: Path) -> FileContext:
    """Build the full context for an .antt file.

    Reads the file and extracts all imports and local declarations.

    Args:
        file: Path to the .antt file.

    Returns:
        FileContext with imports and local declarations.
    """
    content = file.read_text(encoding="utf-8")
    return FileContext(
        file=file,
        imports=parse_imports(content),
        local_decls=parse_local_decls(content),
    )


def find_relevant_lemmas(
    context: FileContext,
    goal_type: str,
    hypothesis_types: list[str],
) -> list[str]:
    """Find lemma names relevant to a goal.

    Strategy:
    1. Extract key symbols from the goal type (function names, operators)
    2. Match against available names
    3. Prioritize lemmas whose names contain goal-relevant keywords

    Args:
        context: FileContext with available names.
        goal_type: The main goal type string.
        hypothesis_types: List of hypothesis type strings.

    Returns:
        Ordered list of relevant lemma names (most relevant first).
    """
    # Extract keywords from goal type
    keywords = _extract_keywords(goal_type)
    for ht in hypothesis_types:
        keywords.update(_extract_keywords(ht))

    # Score each available name by relevance
    scored: list[tuple[float, str]] = []
    for name in context.lemma_names:
        score = _relevance_score(name, keywords, goal_type)
        if score > 0:
            scored.append((score, name))

    # Sort by score descending
    scored.sort(key=lambda x: -x[0])

    return [name for _, name in scored]


def _extract_keywords(text: str) -> set[str]:
    """Extract meaningful keywords from a type expression.

    Splits on operators and common separators, keeping
    function names and type names.
    """
    # Remove operators and special chars, split on whitespace
    cleaned = re.sub(r"[()→≡≢<≤≥>+*\-/^%◌∷∣₁⊥¬⊎∀λ{}:;,.\[\]]", " ", text)
    words = set()
    for w in cleaned.split():
        w = w.strip()
        if len(w) >= 2 and not w.isdigit():
            words.add(w.lower())
    return words


def _relevance_score(name: str, keywords: set[str], goal_type: str) -> float:
    """Score how relevant a lemma name is to the goal keywords.

    Higher score = more relevant.
    """
    score = 0.0
    name_lower = name.lower()
    name_parts = set(re.split(r"[_\-]", name_lower))

    # Direct match: lemma name appears in goal type
    if name in goal_type:
        score += 5.0

    # Keyword overlap
    for kw in keywords:
        if kw in name_lower:
            score += 2.0
        if kw in name_parts:
            score += 1.0

    # Bonus for specific proof-relevant suffixes
    if any(name_lower.endswith(s) for s in ("_comm", "_assoc", "_zero", "_one", "_inv")):
        score += 0.5
    if any(name_lower.startswith(p) for p in ("add_", "mul_", "sub_", "div_", "le_", "lt_")):
        score += 0.5

    return score


def _is_lemma_name(name: str) -> bool:
    """Heuristic: is this name likely a lemma rather than a type/constructor?

    Lemma names tend to be lowercase and contain underscores/hyphens.
    Type names tend to be capitalized. Constructors tend to be short.
    """
    if not name:
        return False
    # Operators are not lemmas
    if name.startswith("◌"):
        return False
    # Very short names (1-2 chars) are likely variables or types
    if len(name) <= 2:
        return False
    # Names starting with uppercase are likely types/constructors
    return not (name[0].isupper() and "_" not in name and "-" not in name)
