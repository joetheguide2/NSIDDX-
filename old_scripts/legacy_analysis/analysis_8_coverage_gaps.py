"""
Analysis 8: Diseases outside HPO/KG coverage.
Shows that HPO is mainly rare/genetic diseases and quantifies the gap.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")
from hpo_loader import hpo

df = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
correct = df["correct_diagnosis"].str.strip().str.rstrip(".").tolist()

in_hpo = []
in_kg = []
for c in correct:
    in_hpo.append(hpo.resolve_disease(c) is not None)
    in_kg.append(hpo.resolve_disease_kg(c) is not None)

df["in_hpo"] = in_hpo
df["in_kg"] = in_kg

print("=== Coverage Analysis ===")
print(f"  Correct diagnosis in HPO: {sum(in_hpo)}/{len(df)} ({sum(in_hpo)/len(df)*100:.1f}%)")
print(f"  Correct diagnosis in KG:  {sum(in_kg)}/{len(df)} ({sum(in_kg)/len(df)*100:.1f}%)")
print(f"  Correct diagnosis in neither: {sum(1 for a,b in zip(in_hpo,in_kg) if not a and not b)}")

# Accuracy breakdown
print("\n=== Accuracy by Database Membership ===")
for col, label in [("in_hpo", "HPO"), ("in_kg", "KG")]:
    for val in [True, False]:
        sub = df[df[col] == val]
        if len(sub) == 0:
            continue
        n = len(sub)
        ddx3 = sub["ddx_3_substring"].mean()
        hpo3 = sub["hpo_3_substring"].mean()
        kg3 = sub["kg_3_substring"].mean()
        rare3 = sub["rare_score_3_substring"].mean()
        print(f"  {label}={val:5}: n={n:3d}, ddx_3={ddx3:.1%}, hpo_3={hpo3:.1%}, kg_3={kg3:.1%}, rare_3={rare3:.1%}")

# LLM-proposed diseases not in HPO
print("\n=== LLM DDx Proposals vs HPO Coverage ===")
not_in_hpo = 0
total_proposed = 0
for _, row in df.iterrows():
    diseases = str(row["ddx_diseases"]).split("; ")
    for d in diseases:
        d = d.strip().lower().rstrip(".")
        if d:
            total_proposed += 1
            if hpo.resolve_disease(d) is None:
                not_in_hpo += 1

print(f"  Total LLM-proposed diseases: {total_proposed}")
print(f"  Not in HPO: {not_in_hpo} ({not_in_hpo/total_proposed*100:.1f}%)")
print(f"  In HPO: {total_proposed - not_in_hpo} ({(total_proposed-not_in_hpo)/total_proposed*100:.1f}%)")

results = {
    "correct_in_hpo": int(sum(in_hpo)),
    "correct_in_kg": int(sum(in_kg)),
    "pct_in_hpo": round(sum(in_hpo)/len(df)*100, 1),
    "pct_in_kg": round(sum(in_kg)/len(df)*100, 1),
    "llm_total_proposed": total_proposed,
    "llm_not_in_hpo": not_in_hpo,
    "llm_pct_not_in_hpo": round(not_in_hpo/total_proposed*100, 1),
}
with open("analysis_8_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved analysis_8_results.json")
