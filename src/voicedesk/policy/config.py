"""Settings for the copied Stage 1 modules (retrieve.py and ingest.py import these names).

Stage 20 runs keyword-only (BM25), like Stage 2: light, no PyTorch, and Stage 1 measured keyword-only at 98% answer
accuracy on its live demo. The documents are Stage 1's synthetic hotel documents, copied by
scripts/sync_sources.py; the index is built on first use into a git-ignored folder.
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RAW_DIR = ROOT / "data" / "policy" / "raw"
INDEX_DIR = Path(os.getenv("S20_POLICY_INDEX_DIR", str(ROOT / "data" / "generated" / "policy_index")))
EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"  # unused: embeddings are off in Stage 20
USE_EMBEDDINGS = False
# Fewer passages than Stage 1's 5: a phone answer is two sentences, and a shorter prompt reaches the first word sooner.
TOP_K = int(os.getenv("S20_POLICY_TOP_K", "4"))
SHARED = "shared"
