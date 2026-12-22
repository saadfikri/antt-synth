# Copyright 2026 Saad Fikri
# SPDX-License-Identifier: Apache-2.0
"""Entry point for `python -m synth` and the `antt-synth` console script."""

from __future__ import annotations

import sys


def main() -> int:
    """Delegate to the CLI main function."""
    # Import here to avoid circular imports when used as a package
    from antt_synth import main as cli_main

    return cli_main()


if __name__ == "__main__":
    sys.exit(main())
