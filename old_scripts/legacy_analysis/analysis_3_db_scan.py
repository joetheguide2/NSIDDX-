"""
Analysis 3: Full-database scan (HPO/KG) contribution.
"""
import pandas as pd, json, sys
sys.path.insert(0, ".")

for label, path in [("qwen-9B", "evaluate_results_qwen-9B-IQ4-XS.csv"),
                     ("qwen-4B", "evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv")]:
    df = pd.read_csv(path)
    print(f"\n=== {label} ===")

    ddx = df["ddx_3_substring"]
    hpo = df["hpo_3_substring"]
    kg  = df["kg_3_substring"]

    # LLM only
    print(f"  ddx_3_substring:                       {ddx.sum():4d}")
    # LLM + DB scan
    llm_db = ddx | hpo | kg
    print(f"  ddx | hpo | kg:                        {llm_db.sum():4d}  (Δ +{llm_db.sum()-ddx.sum()})")
    # DB-only catches (ddx missed)
    db_catch = (~ddx & (hpo | kg)).sum()
    print(f"  DB-only catches (ddx miss):            {db_catch:4d}")
    print(f"  hpo-only (ddx+kg miss):                {(~ddx & ~kg & hpo).sum():4d}")
    print(f"  kg-only (ddx+hpo miss):                {(~ddx & ~hpo & kg).sum():4d}")

    # By cutoff
    for c in [1, 3, 5]:
        ddx_c = df[f"ddx_{c}_substring"]
        hpo_c = df[f"hpo_{c}_substring"]
        kg_c  = df[f"kg_{c}_substring"]
        comb = ddx_c | hpo_c | kg_c
        print(f"  cutoff={c}: ddx={ddx_c.sum():3d}, +hpo={hpo_c.sum():3d}, +kg={kg_c.sum():3d}, combined={comb.sum():3d}")

    # McNemar ddx vs hpo/kg (manual via binomtest)
    from scipy.stats import binomtest
    for metric, name in [(hpo, "hpo"), (kg, "kg")]:
        b = int((~ddx & metric).sum())
        c = int((ddx & ~metric).sum())
        p_m = binomtest(min(b, c), n=b+c, p=0.5).pvalue if (b+c) > 0 else 1.0
        print(f"  McNemar ddx_3 vs {name}_3: p={p_m:.4f}")
