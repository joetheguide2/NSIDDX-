"""
Analysis 6: Accuracy by symptom extraction count + Pearson r.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")
from scipy.stats import pearsonr

df = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
df4 = pd.read_csv("evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv")

for label, d in [("qwen-9B", df), ("qwen-4B", df4)]:
    print(f"\n=== {label} ===")
    bins = [-1, 2, 5, 10, 999]
    lbls = ["0-2", "3-5", "6-10", "11+"]
    d["ext_b"] = pd.cut(d["extract_n_present"], bins=bins, labels=lbls)
    print(f"  {'Bucket':>10} {'n':>5} {'ddx_3':>8} {'hpo_3':>8} {'kg_3':>8} {'rare_3':>8}")
    for label, grp in d.groupby("ext_b", observed=True):
        n = len(grp)
        print(f"  {label:>10} {n:5d} {grp['ddx_3_substring'].mean():>7.1%} "
              f"{grp['hpo_3_substring'].mean():>7.1%} {grp['kg_3_substring'].mean():>7.1%} "
              f"{grp['rare_score_3_substring'].mean():>7.1%}")

    # Pearson r
    print(f"\n  Pearson r with extract_n_present:")
    for col in ["ddx_3_substring", "hpo_3_substring", "kg_3_substring", "rare_score_3_substring",
                "ddx_3_exact", "ddx_3_token"]:
        r, p = pearsonr(d["extract_n_present"], d[col])
        sig = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
        print(f"    {col:<35} r={r:+.4f}  p={p:.4f}  {sig}")

results = {}
for label, d in [("9B", df), ("4B", df4)]:
    correlations = {}
    for col in ["ddx_3_substring", "hpo_3_substring", "kg_3_substring", "rare_score_3_substring"]:
        r, p = pearsonr(d["extract_n_present"], d[col])
        correlations[col] = {"r": round(r, 4), "p": round(p, 6)}
    results[label] = correlations

with open("analysis_6_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved analysis_6_results.json")
