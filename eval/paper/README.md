# Paper evaluation

Code and table-recomputation logic for §4, Tables 3–6, and Appendix B.
**No cohorts or result CSVs are included.**

```text
paper/
├── cohorts/            Put your CUPCase parquet files here (not included)
├── runs/               Put your per-case result CSVs here (not included)
├── compute_tables.py
├── reproduce_tables.sh
└── README.md
```

## Commands

```bash
# Recompute tables from result CSVs that you place in runs/
bash eval/paper/reproduce_tables.sh
# equivalently:
uv run python eval/paper/compute_tables.py

# Machine-readable summary
uv run python eval/paper/compute_tables.py --json
```

## Expected result files

`compute_tables.py` uses these local names by convention:

```text
eval/paper/runs/part_1_qwen9b_semantic.csv   # CUP cohort
eval/paper/runs/exact_qwen9b_semantic.csv    # WELL cohort
```

They are not distributed. Produce them with `eval/evaluate.py` on the
corresponding CUPCase cohorts, or supply your own runs in the same schema.

The schema is the one written by `eval/evaluate.py`; required columns include:

- `ddx_{1,3,5}_{exact,substring,token,semantic}`
- `mondo_{1,3,5}_{exact,substring,token,semantic}`
- `kg_{1,3,5}_{exact,substring,token,semantic}`
- `rare_score_{1,3,5}_{exact,substring,token,semantic}`
- `rare_found_{exact,substring,token,semantic}`
- `extract_raw`

## What `compute_tables.py` computes

| Paper table | Computed? | Source columns |
|---|---|---|
| Table 3 — accuracy by metric | Yes | `ddx_*`, `mondo_5_*`, `kg_5_*`, `rare_found_semantic` |
| Table 4 — rare-scanner contribution | Partly | `rare_found_semantic`, `rare_score_5_semantic`, union with `ddx_5_semantic` |
| Table 5 — accuracy by extraction quality | Yes | counts parsed from `extract_raw` |
| Table 6 — failure taxonomy | Categories 1 and 3 only | parsed counts; `ddx_5_semantic & ~ddx_5_token` |
| Table 7 — four-score guide | Conceptual, in `docs/scoring.md` | — |

### Why extraction counts are parsed from `extract_raw`

The evaluator historically wrote `extract_n_present = 0` for every row. The
underlying extraction console log is stored in `extract_raw` and contains
lines such as `PRESENT (5):`, so the compute script recovers the counts there.
If you change the evaluator, either persist the counts directly or keep the
`PRESENT (n):` line in `extract_raw`.

### What cannot be computed from the stored columns

- **Table 4's mean empty-match confidence** requires per-candidate
  confidences joined to match outcomes.
- **Table 6 categories 2 and 4** involve qualitative coding decisions
  documented in §5, not a single stored column.

## Cohorts

The paper used CUPCase cohorts. Download them yourself; none are included:

| Role | Suggested local path |
|---|---|
| CUP — 500-case random sample | `eval/paper/cohorts/cup_500_random.parquet` |
| WELL — 250-case exact-match sample | `eval/paper/cohorts/well_250_exact.parquet` |
| Full CUPCase corpus (unevaluated) | `eval/paper/cohorts/cupcase_full_3562.parquet` |

Use the CUPCase dataset card and paper for the cohort construction criteria.
