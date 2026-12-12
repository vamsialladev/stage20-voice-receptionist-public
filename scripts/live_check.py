"""Live-mode preflight from the repository root: prints set / missing / invalid per setting, never a value.

python scripts/live_check.py
"""

from __future__ import annotations

import runpy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

if __name__ == "__main__":
    runpy.run_module("voicedesk.live", run_name="__main__")
