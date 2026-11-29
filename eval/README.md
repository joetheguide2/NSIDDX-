# Evaluation

Evaluation code and methodology for the paper. **No evaluation data or result
files are included**; you must supply the cohorts and run outputs yourself.

```text
eval/
├── evaluate.py            Live per-case harness (LLM + symbolic pipeline)
├── paper/
│   ├── cohorts/           Put your CUPCase cohorts here (not included)
│   ├── runs/              Put your per-case result CSVs here (not included)
│   ├── compute_tables.py  Recomputes Tables 3–6 from your result CSVs
│   └── README.md
├── analysis/              Coverage / KB-signal methodology notes
├── old_runs/              Earlier-run methodology notes (no run files)
└── case_study/            Sarcoidosis override walkthrough (no case data)
```

## Fast path — recompute tables from your own runs

```bash
bash eval/paper/reproduce_tables.sh
# or: uv run python eval/paper/compute_tables.py
```

This reads per-case result CSVs that **you** place in `eval/paper/runs/`.
See [`paper/README.md`](paper/README.md) for the expected columns and caveats.

## Live path — rerun the pipeline

```bash
# Start a local OpenAI-compatible LLM first (see nsiddx/llm_client.py)
uv run python eval/evaluate.py \
  /path/to/your/cup_500.parquet \
  /path/to/your/results/cup_500_qwen9b_semantic
```

`evaluate.py` runs, per case:

1. `/extract_symptoms` — LLM structuring + MedSpaCy + HPO resolution
2. `/ddx` — LLM differential diagnosis
3. `/score`, `/score_kg` — symbolic scoring of DDx candidates
4. `/ddx_mondo`, `/ddx_kg` — full-database scans
5. `/rare_disease_scan`, `/score_rare` — optional rare-disease safety net

It matches each candidate list against the ground-truth diagnosis using four
metrics (`exact`, `substring`, `token`, `semantic`) at cutoffs 1/3/5, writes one
CSV row per case, and resumes from the last completed `case_index`.

Live runs require your own `data/kg.feather`, `data/shareable/`, runtime
ontology bundle, and optional `data/hpo_data_final/*.npy`. They will not match
the paper bit-for-bit: generation uses temperature 0.7 and the paper used a
specific Qwen3.5-9B IQ4_XS build.

## Evaluation data

The paper used two cohorts drawn from CUPCase. Download CUPCase yourself and
place the parquet files under `eval/paper/cohorts/` if you want to use the
suggested naming. No CUPCase text or labels are redistributed here.

Suggested local names:

| Role | Suggested path |
|---|---|
| CUP — 500-case random sample | `eval/paper/cohorts/cup_500_random.parquet` |
| WELL — 250-case exact-match sample | `eval/paper/cohorts/well_250_exact.parquet` |
| Full CUPCase corpus (unevaluated) | `eval/paper/cohorts/cupcase_full_3562.parquet` |

## Analyses

These are methodology/analysis notes, not datasets:

| Path | Contents |
|---|---|
| `analysis/kb_signal_analysis.md` | How often the symbolic KB gives positive vs contradictory signal |
| `analysis/phenotype_coverage_report.md` | HPO/KG phenotype coverage methodology |
| `old_runs/evaluation_analysis_legacy.md` | Earlier substring-focused analysis methodology |
| `old_scripts/legacy_analysis/` | Exploratory analysis scripts for earlier runs |
