#!/usr/bin/env python3
"""
evaluate.py — Batch evaluation of NSIDDx+ pipeline on parquet dataset.

Usage:
    uv run python evaluate.py test-00000-of-00001.parquet
"""

import json
import io
import contextlib
import re
import sys
import time
import csv
from pathlib import Path


import pandas as pd

from main import (state, cmd_ddx, cmd_extract_graph, cmd_score,
                  cmd_ddx_hpo, cmd_ddx_kg, cmd_rare_disease_scan, cmd_score_rare)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


RANK_CUTOFFS = (1, 3, 5)
MATCH_METHODS = ("exact", "substring", "token")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def capture_and_save(func, *args, **kwargs):
    buf = io.StringIO()
    error = None
    try:
        with contextlib.redirect_stdout(buf):
            func(*args, **kwargs)
    except Exception as e:
        error = str(e)
        buf.write(f"\n[ERROR] {e}\n")
    return buf.getvalue(), error


def match_exact(result, correct):
    return result.lower() == correct.lower()

def match_substring(result, correct):
    a, b = result.lower(), correct.lower()
    return a in b or b in a

def match_token(result, correct):
    tokens_a = set(result.lower().split())
    tokens_b = set(correct.lower().split())
    if not tokens_a or not tokens_b:
        return False
    overlap = len(tokens_a & tokens_b)
    return overlap / max(len(tokens_a), len(tokens_b)) >= 0.5

MATCH_FUNCS = {
    "exact": match_exact,
    "substring": match_substring,
    "token": match_token,
}


def reset_state():
    """Reset all mutable state fields between cases."""
    state.chat_history = []
    state.patient_name = ""
    state.chat_summary = ""
    state.clinical_note = ""
    state.ddx = ""
    state.patient_symptoms = []
    state.absent_symptoms = []
    state.patient_hpo_ids = set()
    state.absent_hpo_ids = set()
    state.symbolic_scores = None
    state.rare_disease_scan_results = None
    state.active_payload = {
        "presenting_symptoms": {"present": [], "absent": []},
        "past_medical_history": {"present": [], "absent": []},
        "family_history": []
    }


# ---------------------------------------------------------------------------
# Regex parsers for stdout output
# ---------------------------------------------------------------------------

# /score and /score_rare:
#  1    Disease Name                           0.000  0.000  0.000  0.000  both
SCORE_RE = re.compile(
    r'^\s*(\d+)\s{2,}(.+?)\s{3,}(-?\d+\.\d+)\s{2,}(-?\d+\.\d+)\s{2,}'
    r'(\d+\.\d+)\s{2,}(\d+\.\d+)\s{2,}(\S+)',
    re.MULTILINE
)

def parse_score_table(text):
    results = []
    for m in SCORE_RE.finditer(text):
        results.append({
            "disease": m.group(2).strip(),
            "hpo_m": float(m.group(3)),
            "kg_m": float(m.group(4)),
            "hpo_h": float(m.group(5)),
            "kg_h": float(m.group(6)),
            "source": m.group(7),
        })
    return results


# /ddx_hpo and /ddx_kg:
#  1    Disease Name                           0.444   2        0
HYBRID_RE = re.compile(
    r'^\s*(\d+)\s{2,}(.+?)\s{3,}(\d+\.\d+)\s{3,}(\d+)\s{3,}(\d+)',
    re.MULTILINE
)

def parse_hybrid_ranking_table(text):
    results = []
    for m in HYBRID_RE.finditer(text):
        results.append({
            "disease": m.group(2).strip(),
            "score": float(m.group(3)),
            "matched": int(m.group(4)),
            "contradicted": int(m.group(5)),
        })
    return results


# /rare_disease_scan:
#   1. Disease Name
#      Confidence : 0.721
#      Matching   : symptom1, symptom2
RARE_DISEASE_RE = re.compile(r'^\s*(\d+)\.\s+(.+)$', re.MULTILINE)
RARE_CONF_RE    = re.compile(r'^\s+Confidence\s+:\s+([\d.]+)', re.MULTILINE)
RARE_MATCH_RE   = re.compile(r'^\s+Matching\s+:\s+(.+)$', re.MULTILINE)

def parse_rare_scan_results(text):
    results = []
    for dm in RARE_DISEASE_RE.finditer(text):
        disease_end = dm.end()
        # Find the next disease match start (or end of string)
        next_dm = RARE_DISEASE_RE.search(text, disease_end)
        block_end = next_dm.start() if next_dm else len(text)
        block = text[disease_end:block_end]

        conf_m = RARE_CONF_RE.search(block)
        match_m = RARE_MATCH_RE.search(block)
        results.append({
            "disease": dm.group(2).strip(),
            "confidence": float(conf_m.group(1)) if conf_m else 0.0,
            "matching": [
                s.strip() for s in match_m.group(1).split(",")
            ] if match_m else [],
        })
    return results


# /extract_graph:
#   Present Phenotypes: 3
#   Absent Phenotypes: 2
#     HP:0002094  Dyspnea
#     HP:0008830  ¬Chest pain
EXTRACT_PRESENT_RE  = re.compile(r'Present Phenotypes:\s+(\d+)')
EXTRACT_ABSENT_RE   = re.compile(r'Absent Phenotypes:\s+(\d+)')
EXTRACT_HPO_LINE_RE = re.compile(r'\s+(HP:\d+)\s+(.*)')

def parse_extract_counts(text):
    np_ = int(EXTRACT_PRESENT_RE.search(text).group(1)) if EXTRACT_PRESENT_RE.search(text) else 0
    na_ = int(EXTRACT_ABSENT_RE.search(text).group(1)) if EXTRACT_ABSENT_RE.search(text) else 0
    present_ids, absent_ids = [], []
    for line in text.split('\n'):
        m = EXTRACT_HPO_LINE_RE.match(line)
        if m:
            hid, rest = m.group(1), m.group(2)
            if '¬' in rest:
                absent_ids.append(hid)
            elif rest.strip():
                present_ids.append(hid)
    return np_, na_, present_ids, absent_ids


TOTAL_SCORED_RE = re.compile(r'\(([\d,]+)\s+diseases scored from')

def parse_total_scored(text):
    m = TOTAL_SCORED_RE.search(text)
    return int(m.group(1).replace(",", "")) if m else 0


# /ddx: diagnose lines like "- Diagnosis: Disease Name"
DDX_DIAG_RE = re.compile(r'(?:^|\n)[^:\n]*diagnosis:\s*(.+?)$', re.IGNORECASE | re.MULTILINE)
DDX_ARROW_RE = re.compile(r'[→>]\s*([A-Z][^\n\r→>]+?)(?:\s*$|\n)', re.MULTILINE)

def parse_ddx_diseases(text):
    names = []
    for m in DDX_DIAG_RE.finditer("\n" + text):
        name = m.group(1).replace('**', '').strip().rstrip(".")
        if name and len(name) > 2:
            names.append(name)
    if not names:
        for m in DDX_ARROW_RE.finditer(text):
            name = m.group(1).strip().rstrip(".")
            if len(name) > 2:
                names.append(name)
    seen = set()
    result = []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            result.append(n)
    return result


# ---------------------------------------------------------------------------
# Metrics computation
# ---------------------------------------------------------------------------

def compute_metrics(ranked_list, correct_diagnosis, key="disease"):
    """Return dict like {'1_exact': True, '1_substring': False, ...}."""
    results = {}
    for cutoff in RANK_CUTOFFS:
        top_n = ranked_list[:cutoff]
        for method_name in MATCH_METHODS:
            match_fn = MATCH_FUNCS[method_name]
            found = any(match_fn(entry[key], correct_diagnosis) for entry in top_n)
            results[f"{cutoff}_{method_name}"] = found
    return results


# ---------------------------------------------------------------------------
# Pipeline runner
# ---------------------------------------------------------------------------

def run_case(case_summary, correct_diagnosis):
    """Run full pipeline on one case, return flat dict of all outputs + metrics."""
    reset_state()
    state.chat_history = [{"role": "user", "content": case_summary}]
    state.chat_summary = case_summary

    row = {"clean_case_presentation": case_summary, "correct_diagnosis": correct_diagnosis}

    # ---- Step 2: /extract_graph ----
    t0 = time.time()
    raw, err = capture_and_save(cmd_extract_graph, [])
    row["extract_time_sec"] = round(time.time() - t0, 2)
    row["extract_raw"] = raw
    if err:
        row["extract_n_present"] = 0
        row["extract_n_absent"] = 0
        row["extract_present_ids"] = ""
        row["extract_absent_ids"] = ""
    else:
        np_, na_, pid, aid = parse_extract_counts(raw)
        row["extract_n_present"] = np_
        row["extract_n_absent"] = na_
        row["extract_present_ids"] = ",".join(pid)
        row["extract_absent_ids"] = ",".join(aid)

    # ---- Step 3: /ddx ----
    t0 = time.time()
    raw, err = capture_and_save(cmd_ddx)
    row["ddx_time_sec"] = round(time.time() - t0, 2)
    row["ddx_raw"] = raw
    row["ddx_diseases"] = "; ".join(parse_ddx_diseases(raw)) if not err else ""

    # ---- Step 4: /score ----
    t0 = time.time()
    raw, err = capture_and_save(cmd_score, [])
    row["score_time_sec"] = round(time.time() - t0, 2)
    row["score_raw"] = raw
    ddx_ranked = parse_score_table(raw) if not err else []
    row["score_ranked_json"] = json.dumps(ddx_ranked)

    # ---- Step 5: /ddx_hpo ----
    t0 = time.time()
    raw, err = capture_and_save(cmd_ddx_hpo, [])
    row["ddx_hpo_time_sec"] = round(time.time() - t0, 2)
    row["ddx_hpo_raw"] = raw
    hpo_ranked = parse_hybrid_ranking_table(raw) if not err else []
    row["ddx_hpo_ranked_json"] = json.dumps(hpo_ranked)
    row["hpo_total_scored"] = parse_total_scored(raw) if not err else 0

    # ---- Step 6: /ddx_kg ----
    t0 = time.time()
    raw, err = capture_and_save(cmd_ddx_kg, [])
    row["ddx_kg_time_sec"] = round(time.time() - t0, 2)
    row["ddx_kg_raw"] = raw
    kg_ranked = parse_hybrid_ranking_table(raw) if not err else []
    row["ddx_kg_ranked_json"] = json.dumps(kg_ranked)
    row["kg_total_scored"] = parse_total_scored(raw) if not err else 0

    # ---- Step 7: /rare_disease_scan ----
    t0 = time.time()
    raw, err = capture_and_save(cmd_rare_disease_scan)
    row["rare_scan_time_sec"] = round(time.time() - t0, 2)
    row["rare_scan_raw"] = raw
    rare_scan_list = parse_rare_scan_results(raw) if not err else []
    row["rare_scan_results_json"] = json.dumps(rare_scan_list)

    # ---- Step 8: /score_rare ----
    t0 = time.time()
    raw, err = capture_and_save(cmd_score_rare)
    row["score_rare_time_sec"] = round(time.time() - t0, 2)
    row["score_rare_raw"] = raw
    rare_score_ranked = parse_score_table(raw) if not err else []
    row["score_rare_ranked_json"] = json.dumps(rare_score_ranked)

    # ---- Step 9: Metrics ----
    modules = {
        "ddx": ddx_ranked,
        "hpo": hpo_ranked,
        "kg": kg_ranked,
        "rare_score": rare_score_ranked,
    }
    for mod_name, ranked in modules.items():
        for suffix, val in compute_metrics(ranked, correct_diagnosis).items():
            row[f"{mod_name}_{suffix}"] = val

    # rare_scan — no cutoff, just found/not found
    for method_name in MATCH_METHODS:
        match_fn = MATCH_FUNCS[method_name]
        found = any(match_fn(e["disease"], correct_diagnosis) for e in rare_scan_list)
        row[f"rare_found_{method_name}"] = found

    # Total time
    time_cols = [k for k in row if k.endswith("_time_sec")]
    row["total_time_sec"] = round(sum(row[c] for c in time_cols), 2)

    return row


# ---------------------------------------------------------------------------
# Warmup — pre-load all data in the parent process once
# ---------------------------------------------------------------------------

def warmup():
    print("[Warmup] Loading HPO data...")
    from hpo_loader import hpo
    _ = hpo.symptom_name("HP:0000001")

    print("[Warmup] Loading scanner (FAISS, KG, MedEmbed)...")
    from scanner import scanner
    scanner._load()

    print("[Warmup] All data loaded.\n")


# ---------------------------------------------------------------------------
# Main batch entry point
# ---------------------------------------------------------------------------

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    parquet_path = Path(sys.argv[1])
    if not parquet_path.exists():
        print(f"File not found: {parquet_path}")
        sys.exit(1)

    df = pd.read_parquet(str(parquet_path))
    print(f"Loaded {len(df)} cases from {parquet_path}")

    warmup()

    output_path = Path("evaluate_results.csv")
    total = len(df)
    completed_indices = set()
    csv_fieldnames = None

    # Check for existing results (resume support)
    if output_path.exists() and output_path.stat().st_size > 0:
        existing = pd.read_csv(output_path, usecols=["case_index"])
        completed_indices = set(existing["case_index"])
        csv_fieldnames = list(pd.read_csv(output_path, nrows=0).columns)
        print(f"[Checkpoint] {len(completed_indices)} cases already done, resuming")

    # Build list of (case, correct, idx) tuples
    cases = []
    for idx, row_series in df.iterrows():
        cases.append((
            row_series["clean_case_presentation"],
            row_series["correct_diagnosis"],
            idx,
        ))

    # Build expected column template for error rows (no LLM calls needed)
    def build_column_template():
        cols = [
            "clean_case_presentation", "correct_diagnosis",
            "extract_time_sec", "extract_raw", "extract_n_present", "extract_n_absent",
            "extract_present_ids", "extract_absent_ids",
            "ddx_time_sec", "ddx_raw", "ddx_diseases",
            "score_time_sec", "score_raw", "score_ranked_json",
            "ddx_hpo_time_sec", "ddx_hpo_raw", "ddx_hpo_ranked_json", "hpo_total_scored",
            "ddx_kg_time_sec", "ddx_kg_raw", "ddx_kg_ranked_json", "kg_total_scored",
            "rare_scan_time_sec", "rare_scan_raw", "rare_scan_results_json",
            "score_rare_time_sec", "score_rare_raw", "score_rare_ranked_json",
        ]
        for mod in ["ddx", "hpo", "kg", "rare_score"]:
            for cutoff in RANK_CUTOFFS:
                for method in MATCH_METHODS:
                    cols.append(f"{mod}_{cutoff}_{method}")
        for method in MATCH_METHODS:
            cols.append(f"rare_found_{method}")
        cols.extend(["total_time_sec", "case_index"])
        return cols

    csv_header_written = output_path.exists() and output_path.stat().st_size > 0
    done = len(completed_indices)

    remaining_cases = [(c, d, idx) for c, d, idx in cases if idx not in completed_indices]
    if not remaining_cases:
        print("All cases already completed.")
        result_df = pd.read_csv(output_path) if output_path.exists() else pd.DataFrame()
    else:
        print(f"Processing {len(remaining_cases)} cases sequentially...")
        t_batch_start = time.time()
        with open(output_path, "a", newline="") as f:
            writer = None
            try:
                for case, correct, idx in remaining_cases:
                    try:
                        result = run_case(case, correct)
                        result["case_index"] = idx
                    except Exception as e:
                        import traceback
                        result = dict.fromkeys(
                            csv_fieldnames or build_column_template(), ""
                        )
                        result["case_index"] = idx
                        result["clean_case_presentation"] = case[:100]
                        result["correct_diagnosis"] = correct
                        result["extract_raw"] = (
                            f"[ERROR] {e}\n{traceback.format_exc()}"
                        )
                        for col in result:
                            if col.endswith("_time_sec"):
                                result[col] = 0
                            if col in ("hpo_total_scored", "kg_total_scored",
                                       "extract_n_present", "extract_n_absent"):
                                result[col] = 0
                            if any(col.startswith(f"{m}_") for m in
                                   ["ddx_1", "ddx_3", "ddx_5",
                                    "hpo_1", "hpo_3", "hpo_5",
                                    "kg_1", "kg_3", "kg_5",
                                    "rare_score_1", "rare_score_3", "rare_score_5",
                                    "rare_found"]):
                                result[col] = False

                    if writer is None:
                        if csv_fieldnames is None:
                            csv_fieldnames = list(result.keys())
                        writer = csv.DictWriter(f, fieldnames=csv_fieldnames)
                        if not csv_header_written:
                            writer.writeheader()
                            csv_header_written = True

                    writer.writerow({
                        k: result.get(k, "" if not k.endswith("_time_sec") else 0)
                        for k in csv_fieldnames
                    })
                    f.flush()

                    done += 1
                    t_elapsed = time.time() - t_batch_start
                    avg = t_elapsed / done
                    remaining_t = avg * (total - done)
                    print(
                        f"  Done in {result.get('total_time_sec', 0):.1f}s | "
                        f"[{done}/{total}] {done/total*100:.1f}% | "
                        f"elapsed: {t_elapsed/60:.1f}m | "
                        f"ETA: {remaining_t/60:.1f}m | "
                        f"avg: {avg:.1f}s/case"
                    )

            except KeyboardInterrupt:
                print(
                    f"\n\nInterrupted. Results saved to {output_path}. "
                    f"Run again to resume."
                )
                sys.exit(1)

        result_df = pd.read_csv(output_path) if output_path.exists() else pd.DataFrame()
        if not result_df.empty:
            result_df.sort_values("case_index", inplace=True)
        print(f"\nCompleted {len(result_df)} results → {output_path}")

    # Quick summary
    print("\n=== Quick Summary (accuracy) ===")
    metric_cols = [c for c in result_df.columns
                   if any(c.endswith(f"_{m}") for m in MATCH_METHODS)]
    for col in metric_cols:
        hits = int(result_df[col].sum())
        print(f"  {col}: {hits}/{len(result_df)} ({hits/len(result_df)*100:.1f}%)")

    print("\n=== Quick Summary (extraction stats) ===")
    if "extract_n_present" in result_df.columns:
        print(f"  Avg present phenotypes: {result_df['extract_n_present'].mean():.1f}")
    if "extract_n_absent" in result_df.columns:
        print(f"  Avg absent phenotypes: {result_df['extract_n_absent'].mean():.1f}")
    if "hpo_total_scored" in result_df.columns:
        print(f"  Avg HPO diseases scored: {result_df['hpo_total_scored'].mean():.1f}")
    if "kg_total_scored" in result_df.columns:
        print(f"  Avg KG diseases scored: {result_df['kg_total_scored'].mean():.1f}")


if __name__ == "__main__":
    main()
