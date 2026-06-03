"""
Analyse how often the symbolic knowledge base (HPO/KG) gives positive,
zero, or contradictory signal to correct vs incorrect LLM-proposed diagnoses.
"""
import json
import pandas as pd
from hpo_loader import hpo

MODELS = {
    "qwen-9B": "evaluate_results_qwen-9B-IQ4-XS.csv",
    "qwen-4B": "evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv",
}

def get_hpo_count(dx):
    dx_lower = dx.lower().strip().rstrip(".")
    for name, did in hpo._disease_name_to_id.items():
        if name.lower().strip().rstrip(".") == dx_lower:
            return len(hpo._disease_to_symptoms.get(did, {}).get("present", []))
    return 0

def substring_match(correct, candidate):
    cl = correct.lower().strip().rstrip(".")
    dl = candidate.lower().strip()
    if dl.endswith("."):
        dl = dl[:-1].strip()
    return cl in dl or dl in cl

all_rows = []
for label, path in MODELS.items():
    df = pd.read_csv(path)
    for _, row in df.iterrows():
        correct_dx = str(row["correct_diagnosis"])
        n_hpo = get_hpo_count(correct_dx)
        scored = json.loads(row["score_ranked_json"])
        for d in scored:
            all_rows.append({
                "model": label,
                "correct_dx": correct_dx,
                "n_hpo_terms": n_hpo,
                "candidate": d["disease"],
                "is_correct": substring_match(correct_dx, d["disease"]),
                "hybrid": d["hpo_h"] + d["kg_h"],
                "matrix": d["hpo_m"] + d["kg_m"],
                "source": d.get("source", ""),
            })

df_all = pd.DataFrame(all_rows)

lines = []
lines.append("# Symbolic KB Signal Analysis\n")
lines.append("How often the HPO/KG knowledge base gives positive, zero, or contradictory")
lines.append("signal to LLM-proposed correct vs incorrect diagnoses.\n")

# Cross-model summary table
lines.append("## Cross-Model Summary\n")
header = "| Metric |"
sep = "|--------|"
vals_9b = "|"
vals_4b = "|"
for label in MODELS:
    m = df_all[df_all["model"] == label]
    corr = m[m["is_correct"]]
    incorr = m[~m["is_correct"]]
    wc_corr = m[(m["n_hpo_terms"] >= 6) & (m["is_correct"])]

    stats = {
        "Total candidates scored": len(m),
        "Correct diagnoses in DDx": len(corr),
        "Correct hybrid > 0": f"{((corr['hybrid']>0).sum()/len(corr)*100):.1f}%",
        "Correct hybrid = 0": f"{((corr['hybrid']==0).sum()/len(corr)*100):.1f}%",
        "Incorrect hybrid > 0": f"{((incorr['hybrid']>0).sum()/len(incorr)*100):.1f}%",
        "Incorrect hybrid = 0": f"{((incorr['hybrid']==0).sum()/len(incorr)*100):.1f}%",
        "Correct/incorrect rate ratio": f"{((corr['hybrid']>0).sum()/len(corr))/((incorr['hybrid']>0).sum()/len(incorr)):.2f}×",
        "Correct matrix < 0": f"{((corr['matrix']<0).sum()/len(corr)*100):.1f}%",
        "Incorrect matrix < 0": f"{((incorr['matrix']<0).sum()/len(incorr)*100):.1f}%",
        "Well-covered (≥6 HPO) correct hyb > 0": f"{((wc_corr['hybrid']>0).sum()/len(wc_corr)*100):.1f}%",
        "Well-covered correct hyb = 0": f"{((wc_corr['hybrid']==0).sum()/len(wc_corr)*100):.1f}%",
        "Well-covered correct matrix < 0": f"{((wc_corr['matrix']<0).sum()/len(wc_corr)*100):.1f}%",
    }

    header += f" {label} |"
    sep += ":-:|"
    vals_9b += f" {stats['Total candidates scored']} |"
    vals_4b += f" {stats['Total candidates scored']} |"

lines.append(header)
lines.append(sep)
for label in MODELS:
    m = df_all[df_all["model"] == label]
    corr = m[m["is_correct"]]
    incorr = m[~m["is_correct"]]
    wc_corr = m[(m["n_hpo_terms"] >= 6) & (m["is_correct"])]

    s_9b = {
        "Total candidates scored": len(m),
        "Correct diagnoses in DDx": len(corr),
        "Correct hybrid > 0": f"{((corr['hybrid']>0).sum()/len(corr)*100):.1f}%",
        "Correct hybrid = 0": f"{((corr['hybrid']==0).sum()/len(corr)*100):.1f}%",
        "Incorrect hybrid > 0": f"{((incorr['hybrid']>0).sum()/len(incorr)*100):.1f}%",
        "Incorrect hybrid = 0": f"{((incorr['hybrid']==0).sum()/len(incorr)*100):.1f}%",
        "Correct/incorrect rate ratio": f"{((corr['hybrid']>0).sum()/len(corr))/((incorr['hybrid']>0).sum()/len(incorr)):.2f}×",
        "Correct matrix < 0": f"{((corr['matrix']<0).sum()/len(corr)*100):.1f}%",
        "Incorrect matrix < 0": f"{((incorr['matrix']<0).sum()/len(incorr)*100):.1f}%",
        "Well-covered (≥6 HPO) correct hyb > 0": f"{((wc_corr['hybrid']>0).sum()/len(wc_corr)*100):.1f}%",
        "Well-covered correct hyb = 0": f"{((wc_corr['hybrid']==0).sum()/len(wc_corr)*100):.1f}%",
        "Well-covered correct matrix < 0": f"{((wc_corr['matrix']<0).sum()/len(wc_corr)*100):.1f}%",
    }

for metric in stats:
    line = f"| {metric} |"
    for label in MODELS:
        m = df_all[df_all["model"] == label]
        corr = m[m["is_correct"]]
        incorr = m[~m["is_correct"]]
        wc_corr = m[(m["n_hpo_terms"] >= 6) & (m["is_correct"])]

        def v(name):
            if name == "Total candidates scored":
                return str(len(m))
            if name == "Correct diagnoses in DDx":
                return str(len(corr))
            if name == "Correct hybrid > 0":
                return f"{((corr['hybrid']>0).sum()/len(corr)*100):.1f}%"
            if name == "Correct hybrid = 0":
                return f"{((corr['hybrid']==0).sum()/len(corr)*100):.1f}%"
            if name == "Incorrect hybrid > 0":
                return f"{((incorr['hybrid']>0).sum()/len(incorr)*100):.1f}%"
            if name == "Incorrect hybrid = 0":
                return f"{((incorr['hybrid']==0).sum()/len(incorr)*100):.1f}%"
            if name == "Correct/incorrect rate ratio":
                cr = (corr['hybrid']>0).sum()/len(corr)
                ir = (incorr['hybrid']>0).sum()/len(incorr)
                return f"{cr/ir:.2f}×" if ir > 0 else "N/A"
            if name == "Correct matrix < 0":
                return f"{((corr['matrix']<0).sum()/len(corr)*100):.1f}%"
            if name == "Incorrect matrix < 0":
                return f"{((incorr['matrix']<0).sum()/len(incorr)*100):.1f}%"
            if name == "Well-covered (≥6 HPO) correct hyb > 0":
                return f"{((wc_corr['hybrid']>0).sum()/len(wc_corr)*100):.1f}%" if len(wc_corr) > 0 else "N/A"
            if name == "Well-covered correct hyb = 0":
                return f"{((wc_corr['hybrid']==0).sum()/len(wc_corr)*100):.1f}%" if len(wc_corr) > 0 else "N/A"
            if name == "Well-covered correct matrix < 0":
                return f"{((wc_corr['matrix']<0).sum()/len(wc_corr)*100):.1f}%" if len(wc_corr) > 0 else "N/A"
            return "?"

        line += f" {v(metric)} |"
    lines.append(line)

lines.append("")

# --- Per-model detail ---
for label in MODELS:
    m = df_all[df_all["model"] == label]
    corr = m[m["is_correct"]]
    incorr = m[~m["is_correct"]]
    wc_corr = m[(m["n_hpo_terms"] >= 6) & (m["is_correct"])]
    pc_corr = m[(m["n_hpo_terms"] < 6) & (m["is_correct"])]

    lines.append(f"## {label}\n")

    # Source coverage
    src = m["source"].value_counts()
    lines.append("### KB Coverage of Scored Candidates\n")
    lines.append(f"| Source | Count | % |")
    lines.append(f"|--------|------:|--:|")
    for s in ["both", "hpo", "kg_only", "none"]:
        c = src.get(s, 0)
        lines.append(f"| {s} | {c} | {100*c/len(m):.1f}% |")
    has_hpo = src.get("hpo", 0) + src.get("both", 0)
    has_kg = src.get("kg_only", 0) + src.get("both", 0)
    lines.append(f"| **Any HPO** | **{has_hpo}** | **{100*has_hpo/len(m):.1f}%** |")
    lines.append(f"| **Any KG**  | **{has_kg}** | **{100*has_kg/len(m):.1f}%** |")
    lines.append("")

    # Signal by correctness
    lines.append("### Hybrid Signal by Correctness\n")
    lines.append(f"| Signal | Correct (n={len(corr)}) | Incorrect (n={len(incorr)}) |")
    lines.append(f"|--------|:----------------------:|:-------------------------:|")
    for name, col in [("Hybrid > 0", "hybrid"), ("Hybrid = 0", "hybrid"), ("Hybrid ≥ 0", "hybrid"),
                      ("Matrix < 0", "matrix"), ("Matrix > 0", "matrix")]:
        if ">" in name:
            key = "gt"
        elif "<" in name:
            key = "lt"
        else:
            key = "eq"
        c_c = ((corr[col] > 0).sum() if key == "gt"
               else (corr[col] < 0).sum() if key == "lt"
               else (corr[col] == 0).sum())
        c_i = ((incorr[col] > 0).sum() if key == "gt"
               else (incorr[col] < 0).sum() if key == "lt"
               else (incorr[col] == 0).sum())
        lines.append(f"| {name} | {c_c}/{len(corr)} ({100*c_c/len(corr):.1f}%) | {c_i}/{len(incorr)} ({100*c_i/len(incorr):.1f}%) |")
    ratio = ((corr["hybrid"] > 0).sum() / len(corr)) / ((incorr["hybrid"] > 0).sum() / len(incorr))
    lines.append(f"\n**Positive signal ratio (correct/incorrect):** {ratio:.2f}×\n")

    # Well-covered
    lines.append("### Well-Covered (HPO ≥ 6 terms for correct diagnosis)\n")
    lines.append(f"Correct diseases with ≥6 HPO terms found in scored DDx: **{len(wc_corr)}**\n")
    lines.append(f"| Signal | n | % |")
    lines.append(f"|--------|--:|---:|")
    for name, col in [("Hybrid > 0", "hybrid"), ("Hybrid = 0", "hybrid"), ("Matrix < 0", "matrix")]:
        c = (wc_corr[col] > 0).sum() if ">" in name else (wc_corr[col] == 0).sum() if "=" in name else (wc_corr[col] < 0).sum()
        lines.append(f"| {name} | {c}/{len(wc_corr)} | {100*c/len(wc_corr):.1f}% |")
    lines.append("")

    # Poorly-covered
    lines.append("### Poorly-Covered (HPO < 6 terms for correct diagnosis)\n")
    lines.append(f"Correct diseases with <6 HPO terms found in scored DDx: **{len(pc_corr)}**\n")
    lines.append(f"| Signal | n | % |")
    lines.append(f"|--------|--:|---:|")
    for name, col in [("Hybrid > 0", "hybrid"), ("Hybrid = 0", "hybrid"), ("Matrix < 0", "matrix")]:
        c = (pc_corr[col] > 0).sum() if ">" in name else (pc_corr[col] == 0).sum() if "=" in name else (pc_corr[col] < 0).sum()
        lines.append(f"| {name} | {c}/{len(pc_corr)} | {100*c/len(pc_corr):.1f}% |")
    lines.append("")

    # Top false positives
    lines.append("### Incorrect Candidates with Spurious Hybrid Signal (Top 10)\n")
    fp = incorr[incorr["hybrid"] > 0].sort_values("hybrid", ascending=False)
    lines.append(f"Incorrect diagnoses with hybrid > 0: **{len(fp)}/{len(incorr)} ({100*len(fp)/len(incorr):.1f}%)**\n")
    lines.append("| True Dx | Wrong Dx | Hyb | Mat | Source |")
    lines.append("|---------|----------|:---:|:---:|:------:|")
    for _, r in fp.head(10).iterrows():
        lines.append(f"| {r['correct_dx'][:35]} | {r['candidate'][:35]} | {r['hybrid']:.3f} | {r['matrix']:.3f} | {r['source']} |")
    lines.append("")

    # Contradictions on correct diagnoses
    mat_neg = corr[corr["matrix"] < 0].sort_values("matrix")
    lines.append("### Correct Diagnoses with Contradictory Matrix Score\n")
    lines.append(f"Correct diagnoses with matrix < 0: **{len(mat_neg)}/{len(corr)} ({100*len(mat_neg)/len(corr):.1f}%)**\n")
    if len(mat_neg) > 0:
        lines.append("| Correct Dx | Matrix | Hyb | Source |")
        lines.append("|------------|:-----:|:---:|:------:|")
        for _, r in mat_neg.head(10).iterrows():
            lines.append(f"| {r['correct_dx'][:40]} | {r['matrix']:.3f} | {r['hybrid']:.3f} | {r['source']} |")
    lines.append("")

with open("kb_signal_analysis.md", "w") as f:
    f.write("\n".join(lines))
print("Wrote kb_signal_analysis.md")
