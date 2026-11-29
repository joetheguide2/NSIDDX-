"""Central filesystem paths for the NSIDDx repository.

Every module should resolve data through this file instead of using paths
relative to ``__file__``.  The layout is documented in ``data/README.md``.
"""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

DATA_DIR = REPO_ROOT / "data"

# Committed runtime ontology bundle (MONDO-merged HPO profiles).
MONDO_DIR = DATA_DIR / "mondo"

# Generated artefacts from ``scripts/build_hpo_data.py`` and
# ``scripts/build_semantic_indices.py``.  Not included.
HPO_DERIVED_DIR = DATA_DIR / "hpo_data_final"

# PrimeKG v1.0 feather (not included; see data/README.md).
KG_PATH = DATA_DIR / "kg.feather"

# ZebraMap retrieval assets (FAISS index + metadata; not included).
SHAREABLE_DIR = DATA_DIR / "shareable"

CACHE_DIR = DATA_DIR / "cache"
MAPPINGS_DIR = DATA_DIR / "mappings"

EVAL_DIR = REPO_ROOT / "eval"
PAPER_RESULTS_DIR = EVAL_DIR / "paper" / "runs"
PAPER_COHORTS_DIR = EVAL_DIR / "paper" / "cohorts"
