"""
Analysis 4: Correct disease in top-3 scored LLM candidates.
Checks score_ranked_json for correct diagnosis in top 3 by any score.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")

df = pd.read_csv("evaluate_results_qwen-9B-IQ4-XS.csv")
correct = df["correct_diagnosis"].str.strip().str.rstrip(".").str.lower()

in_top3_by_score = []
in_top3_llm = []

for i, row in df.iterrows():
    c = correct.iloc[i]
    # Parse score_ranked_json
    try:
        scored = json.loads(row["score_ranked_json"])
    except (json.JSONDecodeError, TypeError):
        scored = []

    # Check if correct appears in top 3 by any of 4 scores
    # scored is already in rank order from cmd_score output
    top3 = scored[:3]
    found = False
    for entry in top3:
        dname = entry.get("disease", "").lower()
        if c in dname or dname in c:
            found = True
            break
    in_top3_by_score.append(found)
    in_top3_llm.append(row["ddx_3_substring"])

df["correct_in_top3_scored"] = in_top3_by_score
df["correct_in_top3_llm"] = in_top3_llm

print(f"=== qwen-9B: Correct disease position after scoring ===")
print(f"  In top-3 by ddx_3_substring (LLM ranking):      {df['correct_in_top3_llm'].sum():4d} ({df['correct_in_top3_llm'].mean()*100:.1f}%)")
print(f"  In top-3 of score_ranked_json (symbolic ranking): {df['correct_in_top3_scored'].sum():4d} ({df['correct_in_top3_scored'].mean()*100:.1f}%)")

# Agreement matrix
agree = (df['correct_in_top3_llm'] == df['correct_in_top3_scored']).sum()
print(f"  Agreement: {agree}/{len(df)} ({agree/len(df)*100:.1f}%)")

# Cases where LLM had it in top 3 but scoring didn't
llm_yes_score_no = (df['correct_in_top3_llm'] & ~df['correct_in_top3_scored']).sum()
score_yes_llm_no = (~df['correct_in_top3_llm'] & df['correct_in_top3_scored']).sum()
print(f"  LLM top-3, scoring not:  {llm_yes_score_no:4d}")
print(f"  Scoring top-3, LLM not:  {score_yes_llm_no:4d}")

# Also: how many of the ddx_3_substring hits would the symbolic ranker agree with?
agree_hits = (df['correct_in_top3_llm'] & df['correct_in_top3_scored']).sum()
print(f"\n  Both agree (correct in both top-3): {agree_hits:4d}")

results = {
    "llm_top3": int(df['correct_in_top3_llm'].sum()),
    "scored_top3": int(df['correct_in_top3_scored'].sum()),
    "agree": int(agree),
    "llm_yes_score_no": int(llm_yes_score_no),
    "score_yes_llm_no": int(score_yes_llm_no),
    "both_agree": int(agree_hits),
}
with open("analysis_4_results.json", "w") as f:
    json.dump(results, f, indent=2)
print("\nSaved analysis_4_results.json")
