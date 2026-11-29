"""
Analysis 10: Statistical significance across analyses.
McNemar, Cohen's h, Pearson r, Bonferroni.
"""
import pandas as pd, numpy as np, json, sys, math
sys.path.insert(0, ".")
from scipy.stats import binomtest, pearsonr

d9 = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
d4 = pd.read_csv("evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv")

results = {}

# --- McNemar: paired comparison of metrics within 9B ---
print("=== McNemar Tests (qwen-9B) ===")
pairs = [
    ("ddx_3_substring", "hpo_3_substring"),
    ("ddx_3_substring", "kg_3_substring"),
    ("ddx_3_substring", "rare_score_3_substring"),
    ("ddx_3_substring", "rare_found_substring"),
    ("hpo_3_substring", "kg_3_substring"),
    ("ddx_5_substring", "ddx_3_substring"),
    ("rare_score_3_substring", "rare_found_substring"),
]
mcnemar_results = {}
for a, b in pairs:
    b_val = int((~d9[a] & d9[b]).sum())
    c_val = int((d9[a] & ~d9[b]).sum())
    p = binomtest(min(b_val, c_val), n=b_val+c_val, p=0.5).pvalue if (b_val+c_val) > 0 else 1.0
    sig = "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"
    print(f"  {a} vs {b}: p={p:.4f} {sig}")
    mcnemar_results[f"{a}_vs_{b}"] = {"p": float(round(p, 4)), "significant": bool(p < 0.05)}
results["mcnemar"] = mcnemar_results

# --- Cohen's h: effect size 9B vs 4B ---
print("\n=== Cohen's h: qwen-9B vs qwen-4B ===")
def cohens_h(p1, p2):
    return abs(2 * math.asin(math.sqrt(p1)) - 2 * math.asin(math.sqrt(p2)))
cohen_results = {}
for col in ["ddx_3_substring", "ddx_1_exact", "ddx_5_token", "hpo_3_substring", "kg_3_substring"]:
    p1 = d9[col].mean()
    p2 = d4[col].mean()
    h = cohens_h(p1, p2)
    eff = "large" if h >= 0.8 else "medium" if h >= 0.5 else "small" if h >= 0.2 else "negligible"
    print(f"  {col}: 9B={p1:.1%}, 4B={p2:.1%}, h={h:.3f} ({eff})")
    cohen_results[col] = {"p1": float(round(p1, 3)), "p2": float(round(p2, 3)), "h": float(round(h, 3)), "effect": eff}
results["cohens_h"] = cohen_results

# --- Pearson r with Bonferroni correction ---
print("\n=== Pearson r (extract_n_present vs metrics) — Bonferroni corrected ===")
metrics = ["ddx_3_substring", "ddx_3_exact", "ddx_3_token",
           "hpo_3_substring", "kg_3_substring", "rare_score_3_substring",
           "ddx_5_substring"]
n_tests = len(metrics)
pearson_results = {}
for col in metrics:
    r, p_raw = pearsonr(d9["extract_n_present"], d9[col])
    p_corrected = min(p_raw * n_tests, 1.0)
    sig = "***" if p_corrected < 0.001 else "**" if p_corrected < 0.01 else "*" if p_corrected < 0.05 else "ns"
    print(f"  {col:<35} r={r:+.4f}  p_raw={p_raw:.5f}  p_bonf={p_corrected:.5f} {sig}")
    pearson_results[col] = {"r": float(round(r, 4)), "p_raw": float(round(p_raw, 5)), "p_bonf": float(round(p_corrected, 5)), "sig": sig}
results["pearson"] = pearson_results

with open("analysis_10_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved analysis_10_results.json")
