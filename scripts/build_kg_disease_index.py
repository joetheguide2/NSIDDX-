"""
build_kg_disease_index.py

Build data/mondo/kg_disease_to_id.json for PrimeKG disease names.

Inputs:
  data/kg.feather                PrimeKG v1.0 (you supply)
Output:
  data/mondo/kg_disease_to_id.json  {lowercased x_name: str(x_id)} (~17,080 entries)
"""

import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
MONDO_DIR = DATA_DIR / "mondo"
KG_PATH = DATA_DIR / "kg.feather"


def main():
    print("=" * 60)
    print("Building PrimeKG disease name index")
    print("=" * 60)

    import pandas as pd
    import numpy as np

    # 1. Load PrimeKG
    print("\n[1] Loading PrimeKG...")
    kg = pd.read_feather(str(KG_PATH))
    print(f"     {len(kg):,} total rows in PrimeKG")

    # 2. Pre-compute phenotype row counts per x_id
    print("\n[2] Pre-computing phenotype row counts per x_id...")
    pheno = kg[kg["relation"] == "disease_phenotype_positive"]
    pheno_counts = pheno.groupby("x_id").size().to_dict()
    print(f"     {len(pheno_counts):,} x_ids have phenotype data")

    # 3. Collect (x_name, x_id) pairs.
    #    Start with canonical disease names from x_type=='disease' rows.
    #    Then for each disease name, check ALL x_types for the x_id with the most
    #    disease_phenotype_positive rows.  This catches cases like 'pharyngitis'
    #    where the disease row (x_id=2258, MONDO) has 0 phenotype annotations,
    #    but the phenotype row (x_id=25439, HPO) has 16.
    print("\n[3] Collecting unique disease names (preferring x_ids with phenotype data)...")
    disease_names = set(
        kg.loc[kg["x_type"] == "disease", "x_name"]
        .str.strip()
        .str.lower()
        .dropna()
    )
    print(f"     {len(disease_names):,} canonical disease names from x_type=='disease'")

    all_rows = kg[["x_name", "x_id"]].drop_duplicates().copy()
    all_rows["name"] = all_rows["x_name"].str.strip().str.lower()
    all_rows = all_rows[all_rows["name"].isin(disease_names)]
    all_rows["xid"] = all_rows["x_id"].str.strip()
    all_rows["pheno_count"] = all_rows["xid"].map(pheno_counts).fillna(0).astype(int)

    n_before = len(all_rows)
    best = all_rows.loc[all_rows.groupby("name")["pheno_count"].idxmax()]
    n_after = len(best)
    n_dupes = n_before - n_after

    seen = dict(zip(best["name"], best["xid"]))

    print(f"     {len(seen):,} unique disease names collected from {n_before:,} unique (name, xid) pairs")
    print(f"     {n_dupes:,} duplicate names consolidated to best x_id by phenotype count")

    # 4. Save kg_disease_to_id.json
    MONDO_DIR.mkdir(parents=True, exist_ok=True)
    out_path = MONDO_DIR / "kg_disease_to_id.json"
    print(f"\n[3] Saving {out_path} ...")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(seen, f, indent=2, ensure_ascii=False)
    print(f"     {len(seen):,} entries written")

    # 5. (optional) Build MedEmbed embeddings for semantic fallback — skip for now

    print(f"\n{'='*60}")
    print(f"Done. {len(seen):,} PrimeKG disease names indexed.")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
