"""
Re-rank LLM DDx candidates using hybrid scores.
Properly identifies well-covered diseases via HPO lookup.
"""
import pandas as pd
import json
from hpo_loader import hpo

MODELS = {
    "qwen-9B": "evaluate_results_qwen-9B-IQ4-XS.csv",
    "qwen-4B": "evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv",
}
TEST_PARQUET = "test_random_250_seed42.parquet"

# Load test set for correct diagnoses
test_df = pd.read_parquet(TEST_PARQUET)
correct_diagnoses = test_df["correct_diagnosis"].tolist()

# Load HPO data (happens on import via hpo_loader)
# Determine n_hpo_terms per correct diagnosis by looking up the disease in hpo.disease_names
def get_hpo_phenotype_count(correct_dx: str) -> int:
    """Count HPO phenotype terms for the given disease name."""
    dx_lower = correct_dx.lower().strip().rstrip(".")
    found_id = None
    for name, disease_id in hpo._disease_name_to_id.items():
        if name.lower().strip().rstrip(".") == dx_lower:
            found_id = disease_id
            break
    if found_id is None:
        for name, disease_id in hpo._disease_name_to_id.items():
            nl = name.lower().strip().rstrip(".")
            if dx_lower in nl or nl in dx_lower:
                found_id = disease_id
                break
    if found_id is None:
        return 0
    if found_id in hpo._disease_to_symptoms:
        return len(hpo._disease_to_symptoms[found_id].get("present", []))
    return 0

def substring_match(correct: str, candidate: str) -> bool:
    cl = correct.lower().strip().rstrip(".")
    dl = candidate.lower().strip()
    if dl.endswith("."):
        dl = dl[:-1].strip()
    return cl in dl or dl in cl

# Pre-compute HPO counts
hpo_counts = [get_hpo_phenotype_count(dx) for dx in correct_diagnoses]
well_covered_mask = [c >= 6 for c in hpo_counts]
n_wc = sum(well_covered_mask)
n_pc = len(correct_diagnoses) - n_wc
print(f"Total cases: {len(correct_diagnoses)}")
print(f"  Well-covered (HPO >= 6 terms): {n_wc}")
print(f"  Poorly-covered (HPO < 6 terms): {n_pc}")
print(f"  HPO count range: {min(hpo_counts)}-{max(hpo_counts)}, mean={sum(hpo_counts)/len(hpo_counts):.1f}")

for label, path in MODELS.items():
    print(f"\n{'='*70}")
    print(f"  {label}")
    print(f"{'='*70}")
    df = pd.read_csv(path)

    # Baseline: original LLM order
    orig_top1 = 0; orig_top3 = 0; orig_top5 = 0
    # Hybrid sum re-rank
    hyb_top1 = 0; hyb_top3 = 0; hyb_top5 = 0
    # Matrix sum re-rank
    mat_top1 = 0; mat_top3 = 0; mat_top5 = 0

    # Per-case analysis for well-covered breakdown
    wc_orig_top3 = 0; wc_hyb_top3 = 0
    pc_orig_top3 = 0; pc_hyb_top3 = 0

    cases_improved = []
    cases_worsened = []

    for idx, (_, row) in enumerate(df.iterrows()):
        correct_dx = str(row["correct_diagnosis"])
        scored = json.loads(row["score_ranked_json"])
        is_wc = well_covered_mask[idx]

        # Original order
        def rank_of(method, items):
            for r, d in enumerate(items):
                if substring_match(correct_dx, d["disease"]):
                    return r
            return 999

        orig_rank = rank_of(None, scored)

        # Re-rank by hybrid sum (hpo_h + kg_h)
        def hybrid_key(d):
            return d.get("hpo_h", 0.0) + d.get("kg_h", 0.0)

        def matrix_key(d):
            return d.get("hpo_m", 0.0) + d.get("kg_m", 0.0)

        hyb_sorted = sorted(scored, key=hybrid_key, reverse=True)
        mat_sorted = sorted(scored, key=matrix_key, reverse=True)

        hyb_rank = rank_of(None, hyb_sorted)
        mat_rank = rank_of(None, mat_sorted)

        # Aggregate
        if orig_rank == 0: orig_top1 += 1
        if orig_rank < 3: orig_top3 += 1
        if orig_rank < 5: orig_top5 += 1
        if hyb_rank == 0: hyb_top1 += 1
        if hyb_rank < 3: hyb_top3 += 1
        if hyb_rank < 5: hyb_top5 += 1
        if mat_rank == 0: mat_top1 += 1
        if mat_rank < 3: mat_top3 += 1
        if mat_rank < 5: mat_top5 += 1

        if is_wc:
            if orig_rank < 3: wc_orig_top3 += 1
            if hyb_rank < 3: wc_hyb_top3 += 1
        else:
            if orig_rank < 3: pc_orig_top3 += 1
            if hyb_rank < 3: pc_hyb_top3 += 1

        if hyb_rank < 3 and orig_rank >= 3:
            cases_improved.append((correct_dx, hyb_sorted[hyb_rank]["disease"],
                                   hyb_sorted[hyb_rank]["hpo_h"], hyb_sorted[hyb_rank]["kg_h"]))
        if hyb_rank >= 3 and orig_rank < 3:
            cases_worsened.append((correct_dx, orig_rank, hyb_rank,
                                   scored[orig_rank]["hpo_h"], scored[orig_rank]["kg_h"]))

    n = len(df)
    print(f"\n  Original LLM order:")
    print(f"    top-1: {orig_top1:>3d} ({100*orig_top1/n:.1f}%)")
    print(f"    top-3: {orig_top3:>3d} ({100*orig_top3/n:.1f}%)")
    print(f"    top-5: {orig_top5:>3d} ({100*orig_top5/n:.1f}%)")
    print(f"\n  Re-ranked by hybrid_sum (hpo_h + kg_h):")
    print(f"    top-1: {hyb_top1:>3d} ({100*hyb_top1/n:.1f}%) Δ={hyb_top1-orig_top1:+d}")
    print(f"    top-3: {hyb_top3:>3d} ({100*hyb_top3/n:.1f}%) Δ={hyb_top3-orig_top3:+d}")
    print(f"    top-5: {hyb_top5:>3d} ({100*hyb_top5/n:.1f}%)")
    print(f"\n  Re-ranked by matrix_sum (hpo_m + kg_m):")
    print(f"    top-1: {mat_top1:>3d} ({100*mat_top1/n:.1f}%) Δ={mat_top1-orig_top1:+d}")
    print(f"    top-3: {mat_top3:>3d} ({100*mat_top3/n:.1f}%) Δ={mat_top3-orig_top3:+d}")
    print(f"    top-5: {mat_top5:>3d} ({100*mat_top5/n:.1f}%)")

    print(f"\n  Cases improved by hybrid re-rank (missed at orig top-3, caught at hyb top-3):")
    for dx, found, hh, kh in cases_improved:
        print(f"    '{dx}' → found '{found}' (hpo_h={hh:.3f}, kg_h={kh:.3f})")
    if not cases_improved:
        print("    (none)")

    print(f"\n  Cases worsened by hybrid re-rank (caught at orig top-3, missed at hyb top-3):")
    for dx, orank, hrank, hh, kh in cases_worsened:
        print(f"    '{dx}' orig_rank={orank} → hyb_rank={hrank} (hpo_h={hh:.3f}, kg_h={kh:.3f})")
    if not cases_worsened:
        print("    (none)")

    print(f"\n  Well-covered (HPO≥6, n={n_wc}):")
    print(f"    orig top-3: {wc_orig_top3:>3d} ({100*wc_orig_top3/n_wc:.1f}%)")
    print(f"    hyb  top-3: {wc_hyb_top3:>3d} ({100*wc_hyb_top3/n_wc:.1f}%)")
    print(f"  Poorly-covered (HPO<6, n={n_pc}):")
    print(f"    orig top-3: {pc_orig_top3:>3d} ({100*pc_orig_top3/n_pc:.1f}%)")
    print(f"    hyb  top-3: {pc_hyb_top3:>3d} ({100*pc_hyb_top3/n_pc:.1f}%)")
