"""Start the local demo console (127.0.0.1:8720) from the repository root, without installing the package.

python scripts/console.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from voicedesk.web import main

if __name__ == "__main__":
    main()
