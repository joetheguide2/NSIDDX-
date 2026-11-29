#!/usr/bin/env python3
"""Reproduce the headline tables from the NSIDDx paper.

Inputs are per-case result CSVs that YOU supply (none are distributed):

    eval/paper/runs/part_1_qwen9b_semantic.csv   (CUP cohort, local run)
    eval/paper/runs/exact_qwen9b_semantic.csv    (WELL cohort, local run)

Usage:
    uv run python eval/paper/compute_tables.py
    uv run python eval/paper/compute_tables.py --markdown > /tmp/tables.md

Reproduces:
    Table 3  DDx / MONDO / KG / rare-scanner accuracy by matching metric
    Table 4  Rare-scanner sole recovery and combined ceiling
    Table 5  DDx@5 semantic accuracy by extraction quality
    Table 6  Categories 1 and 3 of the failure taxonomy

Table 4's "empty-match confidence" and Table 6's categories 2 and 4 require
qualitative coding / raw scanner confidences that are not stored as columns in
the result CSVs, so they are omitted here.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
RUNS = REPO_ROOT / "eval" / "paper" / "runs"

COHORTS = [
    ("CUP (500 random)", RUNS / "part_1_qwen9b_semantic.csv", 500),
    ("WELL (250 exact)", RUNS / "exact_qwen9b_semantic.csv", 250),
]

PRESENT_RE = re.compile(r"PRESENT \((\d+)\):")


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def extraction_count(raw: object) -> int:
    """Recover extracted-present counts from the stored extraction console log.

    The evaluator historically wrote ``extract_n_present = 0`` for every row,
    but the raw extraction output preserves counts as ``PRESENT (n):``.
    """
    if not isinstance(raw, str):
        return 0
    match = PRESENT_RE.search(raw)
    return int(match.group(1)) if match else 0


def load_cohorts() -> list[tuple[str, pd.DataFrame, int]]:
    loaded = []
    for label, path, expected_n in COHORTS:
        if not path.exists():
            raise SystemExit(
                f"Missing result file: {path}\n"
                "No result files are distributed. Produce them with "
                "eval/evaluate.py on your own CUPCase cohorts, or place your own "
                "run CSV in the expected schema. See eval/paper/README.md."
            )
        frame = pd.read_csv(path)
        if len(frame) != expected_n:
            raise SystemExit(
                f"{path} has {len(frame)} rows, expected {expected_n}"
            )
        frame["extract_n_present_parsed"] = frame["extract_raw"].map(extraction_count)
        loaded.append((label, frame, expected_n))
    return loaded


def table3(cohorts) -> None:
    print("\n## Table 3 — Accuracy by metric\n")
    print("| Metric | CUP exact | CUP token | CUP semantic | WELL exact | WELL token | WELL semantic |")
    print("|---|---:|---:|---:|---:|---:|---:|")

    def row(label: str, column_prefix: str, cutoff: int | None = None):
        cells = []
        for _, frame, _ in cohorts:
            for method in ("exact", "token", "semantic"):
                col = f"{column_prefix}_{cutoff}_{method}" if cutoff else f"{column_prefix}_{method}"
                cells.append(pct(frame[col].mean()))
        print(f"| {label} | " + " | ".join(cells) + " |")

    row("DDx (LLM) @1", "ddx", 1)
    row("DDx (LLM) @3", "ddx", 3)
    row("DDx (LLM) @5", "ddx", 5)
    row("MONDO @5", "mondo", 5)
    row("KG @5", "kg", 5)
    row("Rare scanner any", "rare_found")

    combined = []
    sole = []
    for _, frame, _ in cohorts:
        combined.append((frame["ddx_5_semantic"] | frame["rare_found_semantic"]).mean())
        sole.append((frame["rare_found_semantic"] & ~frame["ddx_5_semantic"]).mean())
    print("")
    print("| Combined metric | CUP | WELL |")
    print("|---|---:|---:|")
    print(f"| Rare scanner sole recovery | {pct(sole[0])} | {pct(sole[1])} |")
    print(f"| DDx@5 ∪ Rare (semantic) | {pct(combined[0])} | {pct(combined[1])} |")


def table4(cohorts) -> None:
    print("\n## Table 4 — Rare-scanner contribution\n")
    print("| Metric | CUP | WELL |")
    print("|---|---:|---:|")
    for label, column in [
        ("Rare scanner any (semantic)", "rare_found_semantic"),
        ("Rare scanner @5 (semantic)", "rare_score_5_semantic"),
        ("Primary DDx @5 (semantic)", "ddx_5_semantic"),
    ]:
        values = [frame[column].mean() for _, frame, _ in cohorts]
        print(f"| {label} | {pct(values[0])} | {pct(values[1])} |")
    combined = [
        (frame["ddx_5_semantic"] | frame["rare_found_semantic"]).mean()
        for _, frame, _ in cohorts
    ]
    print(f"| Pipeline ceiling (DDx@5 ∪ rare) | {pct(combined[0])} | {pct(combined[1])} |")


def table5(cohorts) -> None:
    print("\n## Table 5 — DDx@5 semantic accuracy by extraction quality\n")
    bins = [-1, 0, 2, 5, 9, 10**9]
    labels = ["0 (extraction failure)", "1–2", "3–5 (modal)", "6–9", "10+"]
    print("| Phenotype bin | CUP n | CUP DDx@5 | WELL n | WELL DDx@5 |")
    print("|---|---:|---:|---:|---:|")
    for low, high, label in zip(bins[:-1], bins[1:], labels):
        cells = []
        for _, frame, _ in cohorts:
            mask = (frame["extract_n_present_parsed"] > low) & (
                frame["extract_n_present_parsed"] <= high
            )
            group = frame[mask]
            cells.extend([str(len(group)), pct(group["ddx_5_semantic"].mean()) if len(group) else "—"])
        print(f"| {label} | {cells[0]} | {cells[1]} | {cells[2]} | {cells[3]} |")


def table6_partial(cohorts) -> None:
    print("\n## Table 6 — Reproducible failure categories\n")
    print("| Category | CUP | WELL |")
    print("|---|---:|---:|")
    cat1 = [
        (frame["extract_n_present_parsed"] == 0).mean() for _, frame, _ in cohorts
    ]
    cat3 = [
        (frame["ddx_5_semantic"] & ~frame["ddx_5_token"]).mean()
        for _, frame, _ in cohorts
    ]
    print(f"| Cat 1: extraction failure | {pct(cat1[0])} | {pct(cat1[1])} |")
    print(f"| Cat 3: semantic-only DDx hit | {pct(cat3[0])} | {pct(cat3[1])} |")
    print("\nCategories 2 and 4 require qualitative coding and are not reproduced here.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit a machine-readable summary instead of Markdown tables.",
    )
    args = parser.parse_args()
    cohorts = load_cohorts()

    if args.json:
        summary = {}
        for label, frame, _ in cohorts:
            summary[label] = {
                "ddx_5_exact": float(frame["ddx_5_exact"].mean()),
                "ddx_5_token": float(frame["ddx_5_token"].mean()),
                "ddx_5_semantic": float(frame["ddx_5_semantic"].mean()),
                "mondo_5_semantic": float(frame["mondo_5_semantic"].mean()),
                "kg_5_semantic": float(frame["kg_5_semantic"].mean()),
                "rare_found_semantic": float(frame["rare_found_semantic"].mean()),
                "union_ddx5_rare_semantic": float(
                    (frame["ddx_5_semantic"] | frame["rare_found_semantic"]).mean()
                ),
            }
        print(json.dumps(summary, indent=2))
        return

    print("# NSIDDx paper — reproduced tables")
    print(f"\nCohorts: {', '.join(f'{label} (n={len(frame)})' for label, frame, _ in cohorts)}")
    table3(cohorts)
    table4(cohorts)
    table5(cohorts)
    table6_partial(cohorts)


if __name__ == "__main__":
    main()
