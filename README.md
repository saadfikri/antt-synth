# antt-synth

Automatic proof synthesis for [AnTT](https://github.com/anthropics/rattle/tree/main/antt) (Anthropic Type Theory).

> **Upstream PR**: [anthropics/rattle#1706](https://github.com/anthropics/rattle/pull/1706) — originally contributed to the AnTT monorepo.

`antt-synth` discovers open proof goals (`?holes`) in `.antt` files and
automatically fills them with the correct tactic by trying candidates and
verifying each with the AnTT type checker.

## Quick start

```bash
# Solve all holes in a single file
antt-synth solve myfile.antt

# Preview what would be solved (no file modification)
antt-synth solve --dry-run myfile.antt

# Solve an entire project directory
antt-synth solve-project ./src/

# Generate a detailed report
antt-synth report myfile.antt --format markdown
```

## How it works

```
 .antt file
     |
     v
 Goal Discovery          antt check --allow-holes --goals
     |
     v
 Classification           definitional / arithmetic / inequality / ...
     |
     v
 Tactic Ordering         classifier + generated parametric tactics
     |
     v
 Synthesis Loop          patch-in-place -> antt check -> restore
     |
     v
 Patch / Report          write solved tactics / print report
```

1. **Discovery** -- runs `antt check --allow-holes --goals` to extract
   structured goal information (hypotheses, goal type, computed form).

2. **Classification** -- each goal is classified into one of 12 categories
   (definitional, arithmetic, inequality, boolean, congruence, rewrite,
   ordering, absurdity, inductive, case-split, equality, unknown) using
   heuristics over the goal structure and hypotheses.

3. **Tactic ordering** -- the classifier determines bare-tactic priority
   (`refl`, `omega`, `grind`, `cc`, `simp`, `search`). Then the
   parametric tactic generator adds hypothesis-aware tactics:
   - `rw h refl` / `rw^-1 h refl` -- rewrite with equality hypotheses
   - `cc (h1, h2)` -- congruence closure with hints
   - `grind (lemma)` -- grind with discovered lemma hints
   - `simp (fn)` -- simplify with function definitions
   - `grw (h)` -- generalized rewriting with ordering hypotheses
   - `first_of (t1, t2)` -- try first that succeeds

4. **Synthesis** -- for each tactic candidate, the file is patched
   in-place and verified with `antt check --no-cache`. The original
   content is guaranteed to be restored via `try/finally` and signal
   handlers (SIGINT/SIGTERM).

5. **Caching** -- successful and failed tactic results are cached by
   goal signature (SHA-256 of normalized goal type + hypotheses). This
   avoids redundant `antt check` calls across runs and files.

## Commands

| Command | Description |
|---------|-------------|
| `solve FILE` | Synthesize proofs for holes in a file |
| `solve-project DIR` | Solve all `.antt` files in a project |
| `goals FILE` | Show open goals without solving |
| `report FILE` | Synthesize and generate a detailed report |
| `watch PATH` | Watch a file/directory and re-synthesize on change |

## Options

```
--antt PATH       Path to antt binary (default: antt)
--timeout SECS    Timeout per tactic attempt (default: 30)
--tactics LIST    Comma-separated list of tactics to try
--format FMT      Report format: text, markdown, json (default: text)
--parallel N      Max parallel workers (default: 1)
--dry-run         Show results without modifying files
--no-backup       Don't create .bak backup files
-v, --verbose     Verbose output (DEBUG level)
-q, --quiet       Minimal output (ERROR level only)
--config PATH     Path to antt-synth.toml config file
```

## Configuration

Create `antt-synth.toml` in your project root:

```toml
[synth]
timeout_per_tactic = 30
max_parallel = 4
backup = true

[tactics]
# enabled = ["refl", "omega", "grind", "cc", "simp"]
max_per_goal = 12

[report]
format = "text"

[logging]
level = "INFO"
color = true

[cache]
enabled = true
```

Configuration priority: CLI flags > environment variables (`ANTT_SYNTH_*`) > config file > defaults.

## Architecture

```
synth/
  __init__.py       Public API exports
  parser.py         Parse antt check --goals output into Goal objects
  classifier.py     Classify goals into 12 categories
  lemmas.py         Import analysis and lemma discovery
  tactic_gen.py     Generate parametric tactics from goal context
  tactics.py        Core synthesis engine (patch/check/restore loop)
  discovery.py      Run antt binary (sync + async)
  patcher.py        Apply patches to .antt files
  cache.py          Tactic result caching (SHA-256 signatures)
  reporter.py       Generate text/markdown/json reports
  config.py         Configuration loading (TOML + env + CLI)
  log.py            Structured colored logging
  errors.py         Error types + signal-safe file restoration
```

## Development

```bash
# Run tests (no antt binary required)
uv run --with pytest --with pytest-asyncio python -m pytest tests/ -v

# Run only unit tests (skip integration)
uv run --with pytest python -m pytest tests/ -m "not integration" -v

# Run performance benchmarks
uv run --with pytest python -m pytest tests/test_perf.py -v
```

## License

Apache-2.0. Copyright 2026 Saad Fikri.
