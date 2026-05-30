#!/usr/bin/env python3
"""
evaluate.py — Automated DDx pipeline evaluation

Runs the full clinical pipeline on a case summary, saving all outputs
(graphed figures, scores, FOL strings) to a timestamped output folder.

Usage:
    python evaluate.py "Patient presents with fever, sore throat..."
    python evaluate.py --file case.txt
"""

import json
import io
import contextlib
import sys
from pathlib import Path
from datetime import datetime

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

from main import (state, handle_chat, cmd_summarise_chat, cmd_ddx,
                  cmd_extract_graph, cmd_score, cmd_llm_fol, cmd_extract_fol,
                  cmd_rare_disease_scan, cmd_score_rare, cmd_graph)


def capture_and_save(func, filepath, *args, **kwargs):
    """Run func(*args, **kwargs), capture stdout, save to filepath."""
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            func(*args, **kwargs)
    except Exception as e:
        buf.write(f"\n[ERROR] {e}\n")
    output = buf.getvalue()
    filepath.write_text(output)
    return output


def save_graph(output_dir: Path):
    """Call /graph, save figure PNG + Mermaid code to output_dir."""
    png_path = output_dir / "graph.png"
    original_show = plt.show

    def save_and_close():
        plt.savefig(str(png_path), dpi=150, bbox_inches='tight')
        plt.close()

    plt.show = save_and_close
    output = capture_and_save(cmd_graph, output_dir / "graph_output.txt", [])
    plt.show = original_show

    full_output = output

    mermaid_marker = "MERMAID KNOWLEDGE GRAPH SCHEMA"
    if mermaid_marker in full_output:
        mermaid_html = full_output.split(mermaid_marker)[-1].strip()
        (output_dir / "graph.mmd").write_text(mermaid_html)

    print(f"  -> Graph saved: {png_path}")


def run_eval(case_summary: str, output_root: Path = Path("eval_output")):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_name = "".join(c for c in case_summary[:30] if c.isalnum() or c in " _-").strip().replace(" ", "_")
    case_dir = output_root / f"{timestamp}_{safe_name}" if safe_name else output_root / f"case_{timestamp}"
    ddx_dir = case_dir / "ddx"
    rare_dir = case_dir / "rare"
    ddx_dir.mkdir(parents=True, exist_ok=True)
    rare_dir.mkdir(parents=True, exist_ok=True)

    print(f"\n{'='*62}")
    print(f"EVAL: {case_summary[:80]}...")
    print(f"{'='*62}")

    # ---- Step 1: Interview LLM ----
    print("\n[1/13] Sending case to interview LLM...")
    handle_chat(case_summary)
    (case_dir / "chat_history.txt").write_text(
        "\n\n".join(f"{m['role']}: {m['content']}" for m in state.chat_history)
    )

    # ---- Step 2: Summarise chat ----
    print("[2/13] /summarise_chat...")
    capture_and_save(cmd_summarise_chat, case_dir / "chat_summary.txt")
    (case_dir / "chat_summary_state.txt").write_text(state.chat_summary or "(empty)")

    # ---- Step 3: Generate DDx ----
    print("[3/13] /ddx...")
    capture_and_save(cmd_ddx, case_dir / "ddx.txt")
    (case_dir / "ddx_state.txt").write_text(state.ddx or "(empty)")

    # ---- Step 4: Extract symptoms (graph payload) ----
    print("[4/13] /extract_graph...")
    capture_and_save(cmd_extract_graph, case_dir / "extract_output.txt", [])
    (case_dir / "extracted_symptoms.json").write_text(json.dumps({
        "present_hpo_ids": sorted(state.patient_hpo_ids),
        "absent_hpo_ids": sorted(state.absent_hpo_ids),
        "present_symptoms": state.patient_symptoms,
        "absent_symptoms": state.absent_symptoms,
    }, indent=2))

    # ---- Step 5: Score DDx ----
    print("[5/13] /score...")
    capture_and_save(cmd_score, ddx_dir / "score_output.txt", [])
    if state.symbolic_scores:
        (ddx_dir / "scores.json").write_text(json.dumps([
            {"disease": s.disease_name,
             "hpo_matrix": round(s.hpo_score, 3),
             "kg_matrix": round(s.kg_score, 3),
             "hpo_hybrid": round(s.hpo_hybrid, 3),
             "kg_hybrid": round(s.kg_hybrid, 3),
             "source": s.source}
            for s in state.symbolic_scores
        ], indent=2))
    ddx_scores = list(state.symbolic_scores) if state.symbolic_scores else []

    # ---- Step 6: Extract graph again (per user spec) ----
    print("[6/13] /extract_graph (refresh)...")
    capture_and_save(cmd_extract_graph, case_dir / "extract_output2.txt", [])

    # ---- Step 7: Graph + save (DDx) ----
    print("[7/13] /graph (DDx candidates)...")
    save_graph(ddx_dir)

    # ---- Step 8: /llm_fol ----
    print("[8/13] /llm_fol...")
    capture_and_save(cmd_llm_fol, case_dir / "llm_fol.txt", [])

    # ---- Step 9: /extract_fol ----
    print("[9/13] /extract_fol...")
    capture_and_save(cmd_extract_fol, case_dir / "extract_fol.txt", [])

    # ---- Step 10: Rare disease scan ----
    print("[10/13] /rare_disease_scan...")
    capture_and_save(cmd_rare_disease_scan, rare_dir / "scan_output.txt")
    if state.rare_disease_scan_results:
        (rare_dir / "scan_results.json").write_text(json.dumps(
            {k: (list(v) if isinstance(v, set) else v)
             for k, v in state.rare_disease_scan_results.items()},
            indent=2, default=str
        ))

    # ---- Step 11: Score rare ----
    print("[11/13] /score_rare...")
    capture_and_save(cmd_score_rare, rare_dir / "score_output.txt")
    if state.symbolic_scores:
        (rare_dir / "scores.json").write_text(json.dumps([
            {"disease": s.disease_name,
             "hpo_matrix": round(s.hpo_score, 3),
             "kg_matrix": round(s.kg_score, 3),
             "hpo_hybrid": round(s.hpo_hybrid, 3),
             "kg_hybrid": round(s.kg_hybrid, 3),
             "source": s.source}
            for s in state.symbolic_scores
        ], indent=2))
    rare_scores = list(state.symbolic_scores) if state.symbolic_scores else []

    # ---- Step 12: Extract graph (refresh for rare) ----
    print("[12/13] /extract_graph (refresh)...")
    capture_and_save(cmd_extract_graph, case_dir / "extract_output3.txt", [])

    # ---- Step 13: Graph + save (rare) ----
    print("[13/13] /graph (rare candidates)...")
    save_graph(rare_dir)

    # ---- Write summary ----
    summary_lines = [
        f"Case: {case_summary}",
        f"Output: {case_dir}",
        "",
        f"DDx pipeline: {len(ddx_scores)} diseases scored",
        f"Rare pipeline: {len(rare_scores)} candidates scored",
        "",
        "Top 5 DDx scores:",
    ]
    if ddx_scores:
        for s in ddx_scores[:5]:
            summary_lines.append(
                f"  {s.disease_name:50s} "
                f"HPO_m={s.hpo_score:.3f}  KG_m={s.kg_score:.3f}  "
                f"HPO_h={s.hpo_hybrid:.3f}  KG_h={s.kg_hybrid:.3f}"
            )
    summary_lines.append("")
    summary_lines.append("Top 5 Rare scores:")
    if rare_scores:
        for s in rare_scores[:5]:
            summary_lines.append(
                f"  {s.disease_name:50s} "
                f"HPO_m={s.hpo_score:.3f}  KG_m={s.kg_score:.3f}  "
                f"HPO_h={s.hpo_hybrid:.3f}  KG_h={s.kg_hybrid:.3f}"
            )

    (case_dir / "summary.txt").write_text("\n".join(summary_lines))

    print(f"\n{'='*62}")
    print(f"DONE  ->  {case_dir}")
    print(f"{'='*62}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    if sys.argv[1] == "--file":
        case = Path(sys.argv[2]).read_text().strip()
    else:
        case = " ".join(sys.argv[1:])

    run_eval(case)
