#!/usr/bin/env bash
# Fetch the raw ontologies required to rebuild the NSIDDx knowledge bundle.
#
# Usage:
#   bash scripts/fetch_sources.sh [DATA_RAW_DIR]
#
# HPO and MONDO are downloaded automatically.  PrimeKG and the ZebraMap FAISS
# assets are large / externally hosted and must be placed manually; see
# data/README.md for the expected filenames.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RAW_DIR="${1:-$REPO_ROOT/data/raw}"
mkdir -p "$RAW_DIR"

echo "[1/3] HPO ontology -> $RAW_DIR/hp.obo"
curl -fL --retry 3 -o "$RAW_DIR/hp.obo" \
  "https://purl.obolibrary.org/obo/hp.obo"

echo "[2/3] HPO annotations -> $RAW_DIR/phenotype.hpoa"
curl -fL --retry 3 -o "$RAW_DIR/phenotype.hpoa" \
  "https://purl.obolibrary.org/obo/hp/hpoa/phenotype.hpoa"

echo "[3/3] MONDO ontology -> $RAW_DIR/mondo.owl"
curl -fL --retry 3 -o "$RAW_DIR/mondo.owl" \
  "https://purl.obolibrary.org/obo/mondo.owl"

cat <<'EOF'

Raw ontologies downloaded.

Still required for the full pipeline (not downloadable by this script):

  data/kg.feather
      PrimeKG v1.0. Download from https://zitniklab.hms.harvard.edu/projects/PrimeKG/
      and place the feather file here.

  data/shareable/faiss_index/index.faiss
  data/shareable/faiss_index/index.pkl
  data/shareable/metadata.pkl
      ZebraMap retrieval index. See data/README.md.

Then run:
  uv run python scripts/build_hpo_data.py
  uv run python scripts/build_mondo_bundle.py
  uv run python scripts/build_kg_disease_index.py
  uv run python scripts/build_semantic_indices.py
EOF
