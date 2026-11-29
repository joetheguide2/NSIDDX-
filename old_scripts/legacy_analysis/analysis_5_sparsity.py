"""
Analysis 5: Performance by data sparsity.
Groups diseases by number of HPO phenotype terms available.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")
from hpo_loader import hpo

df = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
correct = df["correct_diagnosis"].str.strip().str.rstrip(".").tolist()

hpo_term_counts = []
kg_edge_counts = []
for c in correct:
    hpo_id = hpo.resolve_disease(c)
    if hpo_id:
        present = hpo.disease_present_ids(hpo_id) or set()
        absent = hpo.disease_absent_ids(hpo_id) or set()
        hpo_term_counts.append(len(present) + len(absent))
    else:
        hpo_term_counts.append(0)

    kg_id = hpo.resolve_disease_kg(c)
    if kg_id:
        kg_ids = kg_id.split("_")
        try:
            kg_df = pd.read_feather("data/kg.feather")
            pheno_edges = kg_df[kg_df["relation"] == "disease_phenotype_positive"]
            kg_pheno_counts = pheno_edges.groupby("x_id").size().to_dict()
            total = sum(kg_pheno_counts.get(kid, 0) for kid in kg_ids)
        except:
            total = 0
        kg_edge_counts.append(total)
    else:
        kg_edge_counts.append(0)

df["hpo_pheno_count"] = hpo_term_counts
df["kg_pheno_count"] = kg_edge_counts

bins = [-1, 0, 5, 10, 25, 9999]
labels = ["0", "1-5", "6-10", "11-25", "26+"]
df["hpo_bucket"] = pd.cut(df["hpo_pheno_count"], bins=bins, labels=labels)

print("=== Performance by HPO phenotype terms ===")
for label, grp in df.groupby("hpo_bucket", observed=True):
    n = len(grp)
    ddx3 = grp["ddx_3_substring"].mean()
    hpo3 = grp["hpo_3_substring"].mean()
    kg3 = grp["kg_3_substring"].mean()
    rare3 = grp["rare_score_3_substring"].mean()
    print(f"  HPO terms {label:>5}: n={n:3d}, ddx_3={ddx3:.1%}, hpo_3={hpo3:.1%}, kg_3={kg3:.1%}, rare_3={rare3:.1%}")

# KG-based
df["kg_bucket"] = pd.cut(df["kg_pheno_count"], bins=bins, labels=labels)
print("\n=== Performance by KG phenotype edges ===")
for label, grp in df.groupby("kg_bucket", observed=True):
    n = len(grp)
    ddx3 = grp["ddx_3_substring"].mean()
    hpo3 = grp["hpo_3_substring"].mean()
    kg3 = grp["kg_3_substring"].mean()
    rare3 = grp["rare_score_3_substring"].mean()
    print(f"  KG edges  {label:>5}: n={n:3d}, ddx_3={ddx3:.1%}, hpo_3={hpo3:.1%}, kg_3={kg3:.1%}, rare_3={rare3:.1%}")

results = {
    "hpo_buckets": {str(k): {"n": int(len(g)), "ddx_3": float(g["ddx_3_substring"].mean()),
                             "hpo_3": float(g["hpo_3_substring"].mean()), "kg_3": float(g["kg_3_substring"].mean())}
                    for k, g in df.groupby("hpo_bucket", observed=True)},
    "kg_buckets": {str(k): {"n": int(len(g)), "ddx_3": float(g["ddx_3_substring"].mean()),
                            "kg_3": float(g["kg_3_substring"].mean())}
                   for k, g in df.groupby("kg_bucket", observed=True)},
}
with open("analysis_5_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved analysis_5_results.json")
