"""
Analysis 9: Performance on well-covered diseases (≥6 HPO phenotype terms).
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")
from hpo_loader import hpo

df = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
correct = df["correct_diagnosis"].str.strip().str.rstrip(".").tolist()

hpo_counts = []
for c in correct:
    hpo_id = hpo.resolve_disease(c)
    if hpo_id:
        present = hpo.disease_present_ids(hpo_id) or set()
        absent = hpo.disease_absent_ids(hpo_id) or set()
        hpo_counts.append(len(present) + len(absent))
    else:
        hpo_counts.append(0)

df["hpo_pheno_count"] = hpo_counts
well_covered = df[df["hpo_pheno_count"] >= 6]
poor_covered = df[df["hpo_pheno_count"] < 6]

print("=== Well-Covered Diseases (≥6 HPO phenotype terms) ===")
print(f"  Well-covered: {len(well_covered)}/{len(df)} ({len(well_covered)/len(df)*100:.1f}%)")
print(f"  Poorly-covered: {len(poor_covered)}/{len(df)} ({len(poor_covered)/len(df)*100:.1f}%)")

for label, sub in [("Well-covered (≥6)", well_covered), ("Poorly-covered (<6)", poor_covered), ("All", df)]:
    n = len(sub)
    if n == 0:
        continue
    print(f"\n  {label} (n={n}):")
    for cutoff in [1, 3, 5]:
        for metric in ["substring"]:
            ddx_col = f"ddx_{cutoff}_{metric}"
            hpo_col = f"hpo_{cutoff}_{metric}"
            kg_col = f"kg_{cutoff}_{metric}"
            rare_col = f"rare_score_{cutoff}_{metric}"
            print(f"    ddx_{cutoff}_{metric}: {sub[ddx_col].mean():.1%}    "
                  f"hpo_{cutoff}_{metric}: {sub[hpo_col].mean():.1%}    "
                  f"kg_{cutoff}_{metric}: {sub[kg_col].mean():.1%}    "
                  f"rare_{cutoff}_{metric}: {sub[rare_col].mean():.1%}")

results = {
    "n_well_covered": len(well_covered),
    "n_poor_covered": len(poor_covered),
    "well_metrics": {f"ddx_{c}_substring": float(well_covered[f"ddx_{c}_substring"].mean())
                     for c in [1,3,5]},
    "poor_metrics": {f"ddx_{c}_substring": float(poor_covered[f"ddx_{c}_substring"].mean())
                     for c in [1,3,5]},
}
with open("analysis_9_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved analysis_9_results.json")
