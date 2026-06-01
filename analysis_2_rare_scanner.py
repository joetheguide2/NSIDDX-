"""
Analysis 2: Rare Disease Scanner Contribution.
Quantifies how many cases the rare scanner catches that the primary DDx misses.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")

for label, path in [("qwen-9B", "evaluate_results_qwen-9B-IQ4-XS.csv"),
                     ("qwen-4B", "evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv")]:
    df = pd.read_csv(path)
    print(f"\n=== {label} ===")
    ddx_only = df["ddx_3_substring"]
    rare_3   = df["rare_score_3_substring"]
    rare_f   = df["rare_found_substring"]

    # Baseline: ddx alone
    print(f"  ddx_3_substring alone:         {ddx_only.sum():4d} ({ddx_only.mean()*100:.1f}%)")
    # Add rare at same cutoff
    combined_3 = ddx_only | rare_3
    print(f"  + rare_score_3_substring:      {combined_3.sum():4d} ({combined_3.mean()*100:.1f}%)  (Δ +{combined_3.sum()-ddx_only.sum()})")
    # Add rare at any position (rare_found)
    combined_f = ddx_only | rare_f
    print(f"  + rare_found_substring:        {combined_f.sum():4d} ({combined_f.mean()*100:.1f}%)  (Δ +{combined_f.sum()-ddx_only.sum()})")

    # Cases where only rare caught it (ddx missed at all cutoffs)
    ddx_any = df["ddx_1_exact"] | df["ddx_3_substring"] | df["ddx_5_substring"]
    rare_only_3  = (~ddx_any & rare_3).sum()
    rare_only_f  = (~ddx_any & rare_f).sum()
    print(f"  Cases where only rare_3 caught it:  {rare_only_3:4d}")
    print(f"  Cases where only rare_found caught: {rare_only_f:4d}")

    # Also: rare at cutoff 1 vs 3 vs 5
    for c in [1, 3, 5]:
        col = f"rare_score_{c}_substring"
        print(f"  rare_score_{c}_substring: {df[col].sum():4d} ({df[col].mean()*100:.1f}%)")

    # McNemar: is rare signif different from ddx? (manual implementation)
    b = int((~ddx_only & rare_3).sum())
    c = int((ddx_only & ~rare_3).sum())
    from scipy.stats import binomtest
    p_mcnemar = binomtest(min(b, c), n=b+c, p=0.5).pvalue if (b+c) > 0 else 1.0
    print(f"  McNemar ddx_3 vs rare_3: b={b}, c={c}, p={p_mcnemar:.4f} {'(significant)' if p_mcnemar < 0.05 else '(n.s.)'}")

# Both models have identical rare_found because scanner is deterministic
print("\n  Note: rare_scanner results are identical across models (FAISS-based, no LLM dependency).")
print("  The 71 cases where rare_found=1 represent the scanner's static recall baseline.")
