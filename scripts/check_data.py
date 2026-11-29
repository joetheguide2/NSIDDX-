#!/usr/bin/env python3
"""Report which NSIDDx data assets are present.

No data is distributed with the repository. Everything listed here is
user-supplied; this script only checks what is currently available.

Usage:
    uv run python scripts/check_data.py
    uv run python scripts/check_data.py --strict   # non-zero if core data missing
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA = REPO_ROOT / "data"

GROUPS = {
    "Runtime ontology bundle (core CLI, extraction, scoring)": [
        DATA / "mondo" / "symptom_catalog.json",
        DATA / "mondo" / "symptom_synonym_map.json",
        DATA / "mondo" / "disease_catalog.json",
        DATA / "mondo" / "disease_symptom_profiles.json",
        DATA / "mondo" / "synonym_to_disease.json",
        DATA / "mondo" / "kg_disease_to_id.json",
    ],
    "PrimeKG bundle (KG scoring, /score_kg, /ddx_kg, graph edges)": [
        DATA / "kg.feather",
    ],
    "ZebraMap retrieval assets (rare disease scanner)": [
        DATA / "shareable" / "faiss_index" / "index.faiss",
        DATA / "shareable" / "faiss_index" / "index.pkl",
        DATA / "shareable" / "metadata.pkl",
    ],
    "Local-only / licence-gated (never commit)": [
        DATA / "mappings" / "umls_to_mondo_mapping.json",
    ],
    "Generated embeddings (optional semantic fallback)": [
        DATA / "hpo_data_final" / "symptom_embeddings.npy",
        DATA / "hpo_data_final" / "disease_embeddings.npy",
        DATA / "hpo_data_final" / "kg_disease_embeddings.npy",
    ],
    "Raw ontology sources (needed to build the runtime bundle)": [
        DATA / "raw" / "hp.obo",
        DATA / "raw" / "mondo.owl",
        DATA / "raw" / "phenotype.hpoa",
    ],
    "Evaluation cohorts (you supply)": [
        REPO_ROOT / "eval" / "paper" / "cohorts" / "cup_500_random.parquet",
        REPO_ROOT / "eval" / "paper" / "cohorts" / "well_250_exact.parquet",
    ],
    "Evaluation result CSVs (you supply)": [
        REPO_ROOT / "eval" / "paper" / "runs" / "part_1_qwen9b_semantic.csv",
        REPO_ROOT / "eval" / "paper" / "runs" / "exact_qwen9b_semantic.csv",
    ],
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit non-zero if the core runtime bundle is incomplete.",
    )
    args = parser.parse_args()

    print(f"Repository: {REPO_ROOT}")
    print("No data is distributed with this repository; all assets are user-supplied.\n")

    missing_core = 0
    for title, paths in GROUPS.items():
        print(title)
        for path in paths:
            exists = path.exists()
            size = f"{path.stat().st_size / 1_048_576:,.1f} MB" if exists else "missing"
            mark = "OK " if exists else "-- "
            print(f"  {mark} {path.relative_to(REPO_ROOT)}  ({size})")
            if not exists and title.startswith("Runtime ontology"):
                missing_core += 1
        print()

    if missing_core:
        print("The runtime ontology bundle is incomplete; the CLI cannot start.")
        print("See data/README.md for the build/supply steps.")
        if args.strict:
            sys.exit(1)
    else:
        print("Runtime ontology bundle is present. Missing optional groups disable")
        print("only the features named in their headings.")


if __name__ == "__main__":
    main()
