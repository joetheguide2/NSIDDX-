"""
Analysis 1: Why substring is the primary metric.
Shows that exact match penalises formatting (periods, parentheticals, case)
while substring captures meaningful overlap.
"""
import pandas as pd
import json, sys, re
import numpy as np
sys.path.insert(0, ".")

d9 = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
d4 = pd.read_csv("evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv")

def count_disagreements(df, label):
    exact = df["ddx_3_exact"]
    substr = df["ddx_3_substring"]
    token = df["ddx_3_token"]

    e_only = (exact & ~substr).sum()
    s_only = (~exact & substr).sum()
    s_not_t = (substr & ~token).sum()
    t_not_s = (token & ~substr).sum()
    any_hit = (exact | substr | token).sum()

    print(f"\n=== {label} (n={len(df)}) ===")
    print(f"  ddx_3_exact:                  {exact.sum():4d} ({exact.mean()*100:.1f}%)")
    print(f"  ddx_3_substring:              {substr.sum():4d} ({substr.mean()*100:.1f}%)")
    print(f"  ddx_3_token:                  {token.sum():4d} ({token.mean()*100:.1f}%)")
    print(f"  Any match (exact|substr|token): {any_hit:4d}")
    print(f"  Exact-only (substr miss):     {e_only:4d}")
    print(f"  Substring-only (exact miss):  {s_only:4d}")
    print(f"  Substring yes, token no:      {s_not_t:4d}")
    print(f"  Token yes, substring no:      {t_not_s:4d}")

    # Show examples where exact fails but substring succeeds
    examples = df[~exact & substr].head(8)
    print(f"\n  Examples where exact=0, substring=1:")
    for _, r in examples.iterrows():
        print(f"    correct: {r['correct_diagnosis'][:70]}")
    print(f"    ...")

    return {"exact": int(exact.sum()), "substring": int(substr.sum()), "token": int(token.sum()),
            "exact_only": int(e_only), "substring_only": int(s_only)}

r9 = count_disagreements(d9, "qwen-9B")
r4 = count_disagreements(d4, "qwen-4B")

# Save summary as JSON for report
summary = {
    "9B": r9,
    "4B": r4,
    "note": "Substring captures meaningful disease name overlap while tolerating formatting (periods, parentheticals) and minor abbreviation differences that exact match penalises."
}
with open("analysis_1_results.json", "w") as f:
    json.dump(summary, f, indent=2)
print("\nSaved analysis_1_results.json")
