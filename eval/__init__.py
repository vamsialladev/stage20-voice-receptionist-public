"""Stage 20 evaluation: synthetic call sets, audio generation, an independent scorer and the runner."""

import sys
from pathlib import Path

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:  # `python -m eval.run_eval` from the repo root, without installing the package
    sys.path.insert(0, _SRC)
