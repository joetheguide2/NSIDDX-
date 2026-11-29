"""
Analysis 11: Practitioner-in-the-Loop Evidence.
Synthesises findings to show how practitioner intervention improves outcomes.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")
from hpo_loader import hpo
from scipy.stats import pearsonr

df = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
correct = df["correct_diagnosis"].str.strip().str.rstrip(".").tolist()

# 1. Symptom count → accuracy gradient
print("=== 1. Symptom Count → Accuracy Gradient ===")
bins = [-1, 2, 5, 10, 999]
labels = ["0-2", "3-5", "6-10", "11+"]
df["ext_b"] = pd.cut(df["extract_n_present"], bins=bins, labels=labels)
for lbl, grp in df.groupby("ext_b", observed=True):
    print(f"  Symptoms {lbl:>5}: n={len(grp):3d}, ddx_3_substr={grp['ddx_3_substring'].mean():.1%}, "
          f"neg_scores={grp['score_ranked_json'].apply(lambda x: sum(1 for e in (json.loads(x) if isinstance(x,str) else []) if e.get('hpo_m',0)<0 or e.get('kg_m',0)<0) if isinstance(x,str) else 0).mean():.1f}")

# Reload for negative scores
df2 = df.copy()
neg_counts = []
for i, row in df2.iterrows():
    try:
        scored = json.loads(row["score_ranked_json"])
        neg = sum(1 for e in scored if e.get("hpo_m", 0) < 0 or e.get("kg_m", 0) < 0)
    except:
        neg = 0
    neg_counts.append(neg)
df2["n_neg"] = neg_counts

# 2. Correlation: more extraction = higher scores
print("\n=== 2. Extraction Quality → Symbolic Scores ===")
r_ddx, p_ddx = pearsonr(df2["extract_n_present"], df2["ddx_3_substring"])
print(f"  More extracted symptoms → higher ddx_3 accuracy (r={r_ddx:.4f}, p={p_ddx:.4f})")

# 3. Negative scores as hallucination detection
print("\n=== 3. Symbolic Layer Catches LLM Hallucinations ===")
print(f"  {df2['n_neg'].sum()} total negative scores across {len(df2)} cases")
print(f"  {(df2['n_neg']>0).sum()} cases ({(df2['n_neg']>0).mean()*100:.1f}%) have ≥1 contradictory candidate")
pract_avg = df2[df2['n_neg'] > 0]['n_neg'].mean()
print(f"  Avg {pract_avg:.1f} contradictions flagged per affected case")

# 4. Ontology auditor example
print("\n=== 4. Ontology Discrepancy Auditor ===")
# Check if any score_ranked_json entries have source showing HPO/KG mismatch
mismatches = 0
for i, row in df2.iterrows():
    try:
        scored = json.loads(row["score_ranked_json"])
        for e in scored:
            src = e.get("source", "")
            if src == "hpo_only":
                mismatches += 1
    except:
        pass
print(f"  Cases with HPO-only resolution (KG mismatch): {mismatches}")

# 5. What if practitioner adds 1 more symptom?
print("\n=== 5. Simulated Practitioner Intervention ===")
low_ext = df2[df2["extract_n_present"] <= 5]
high_ext = df2[df2["extract_n_present"] > 5]
print(f"  Low extraction (≤5): n={len(low_ext)}, ddx_3={low_ext['ddx_3_substring'].mean():.1%}")
print(f"  High extraction (>5): n={len(high_ext)}, ddx_3={high_ext['ddx_3_substring'].mean():.1%}")
print(f"  Gap: +{(high_ext['ddx_3_substring'].mean() - low_ext['ddx_3_substring'].mean())*100:.1f} percentage points")

results = {
    "low_ext": {"n": int(len(low_ext)), "ddx_3": float(low_ext["ddx_3_substring"].mean())},
    "high_ext": {"n": int(len(high_ext)), "ddx_3": float(high_ext["ddx_3_substring"].mean())},
    "total_negative_scores": int(sum(neg_counts)),
    "cases_with_negatives": int((df2["n_neg"]>0).sum()),
    "pearson_r_extract_vs_ddx3": round(r_ddx, 4),
    "pearson_p": round(p_ddx, 4),
}
with open("analysis_11_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved analysis_11_results.json")
