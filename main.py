"""Entry point for the Sandbox Smart R1 <-> Artisan bridge GUI."""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running directly from the project root during development
# (before the package is `pip install -e .`'d).
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from sandbox_bridge.app import main  # noqa: E402

if __name__ == "__main__":
    main()
