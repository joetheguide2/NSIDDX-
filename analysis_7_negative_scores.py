"""
Analysis 7: Incorrect diseases ruled out via negative scores.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")

df = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")

neg_counts = []
total_candidates = 0
examples = []

for i, row in df.iterrows():
    try:
        scored = json.loads(row["score_ranked_json"])
    except:
        scored = []
    total_candidates += len(scored)
    neg = sum(1 for e in scored if e.get("hpo_m", 0) < 0 or e.get("kg_m", 0) < 0)
    neg_counts.append(neg)

    # Collect examples
    if neg >= 2 and len(examples) < 5:
        disease_names = [e["disease"] for e in scored if e.get("hpo_m", 0) < 0 or e.get("kg_m", 0) < 0]
        examples.append({
            "case": row["correct_diagnosis"][:60],
            "negatives": disease_names[:3],
            "scores": [{k: v for k, v in e.items() if k in ("disease","hpo_m","kg_m")}
                       for e in scored if e.get("hpo_m", 0) < 0 or e.get("kg_m", 0) < 0][:3]
        })

df["n_negative_scores"] = neg_counts

print("=== Negative Score Analysis ===")
print(f"  Total LLM DDx candidates scored: {total_candidates}")
print(f"  Cases with ≥1 negative score:    {(df['n_negative_scores']>0).sum()} ({(df['n_negative_scores']>0).mean()*100:.1f}%)")
print(f"  Cases with ≥2 negative scores:   {(df['n_negative_scores']>=2).sum()} ({(df['n_negative_scores']>=2).mean()*100:.1f}%)")
print(f"  Mean negatives per case:          {df['n_negative_scores'].mean():.2f}")
print(f"  Max negatives per case:           {df['n_negative_scores'].max()}")
print(f"  Total negative scores across all cases: {neg_counts}")

# Cases where ALL LLM candidates got negative scores
all_neg = (df['n_negative_scores'] == df['score_ranked_json'].apply(
    lambda x: len(json.loads(x)) if isinstance(x, str) else 0)).sum()
print(f"  Cases where ALL candidates have negative scores: {all_neg}")

print("\n  Example cases:")
for ex in examples:
    print(f"    Correct: {ex['case']}")
    for s in ex["scores"]:
        print(f"      {s['disease'][:40]:40s}  hpo_m={s['hpo_m']:+.3f}  kg_m={s['kg_m']:+.3f}")
    print()

results = {
    "total_candidates": total_candidates,
    "cases_with_neg": int((df["n_negative_scores"]>0).sum()),
    "pct_with_neg": round((df["n_negative_scores"]>0).mean()*100, 1),
    "mean_neg_per_case": round(df["n_negative_scores"].mean(), 2),
    "max_neg": int(df["n_negative_scores"].max()),
}
with open("analysis_7_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("Saved analysis_7_results.json")
