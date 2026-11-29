# Old scripts

Superseded code, prototypes, backups, and restored exploratory analysis.
Nothing here is imported by `nsiddx/`. It is kept for provenance and because
Appendix B of the paper promises transparency about earlier runs.

```text
old_scripts/
├── fetch_hpo_data_legacy.py   Older network-downloading HPO builder
├── fix_disease_matching.py    Record of a matching fix that was applied to the live code
├── new_graph.py               Standalone matplotlib graph prototype
├── new_graph.py~              Editor backup of the above
├── scrape_hpo.py~             Editor backup of an early scraper
├── scratch/                   Early integration-test drivers (stale absolute paths)
├── shared_assets/             Early HPO lookup + scoring prototypes
└── legacy_analysis/           Analysis scripts restored from git history
```

## Notes on individual files

### `fetch_hpo_data_legacy.py`

The original `build_hpo_data.py`. It downloads `hp.obo` and
`phenotype.hpoa` and writes an `hpo_cleaned_data/` schema that predates the
MONDO merge. The current pipeline uses `scripts/build_hpo_data.py` instead.

### `fix_disease_matching.py`

A patch-note script rather than an executable pipeline stage. Its three fixes
were applied to `nsiddx/cli.py` / `nsiddx/scanner.py`; the file documents what
changed and is not needed at runtime.

### `new_graph.py` / `new_graph.py~`

Standalone NetworkX + matplotlib rendering experiment for a sarcoidosis graph.
The maintained implementation is `nsiddx/graph_engine.py`.

### `scratch/`

Early end-to-end integration drivers (`comprehensive_test.py`,
`test_graph.py`). They contain hard-coded absolute paths from the original
author's machine and import the old top-level module layout. Useful as a record
of the manual test flow, not runnable as-is.

### `shared_assets/`

The pre-package prototypes of the HPO lookup layer and hybrid scoring
functions. The maintained versions are `nsiddx/hpo_loader.py` and
`nsiddx/symbolic_engine.py`.

### `legacy_analysis/`

Restored from commit `7938cd5^` (the commit that removed them). These scripts
produced the exploratory analyses for the qwen-9B / qwen-4B runs:

```text
analysis_1_primary_metric.py      exact vs substring vs token disagreements
analysis_2_rare_scanner.py        rare-scanner contribution
analysis_3_db_scan.py             full-database scan contribution
analysis_4_llm_ranking.py         LLM ranking behaviour
analysis_5_sparsity.py            performance vs phenotype sparsity
analysis_6_symptom_count.py       accuracy vs number of extracted symptoms
analysis_7_negative_scores.py     contradictions / rule-outs
analysis_8_coverage_gaps.py       HPO/KG coverage gaps
analysis_9_well_covered.py        well-covered disease subset
analysis_10_significance.py       paired significance tests
analysis_11_practitioner_loop.py  intervention-oriented synthesis
analysis_kb_signal.py             KB positive/zero/contradictory signal
analysis_rerank_hybrid.py         hybrid re-ranking experiment
```

They expect the older CSVs (`evaluate_results_qwen-9B-IQ4-XS.csv`,
`evaluate_results_qwen3-4B-instruct-UDQ4_k_L.csv`) in the working directory and
use the pre-final column names (`hpo_*`, `rare_score_*`). See
[`../eval/old_runs/README.md`](../eval/old_runs/README.md) for how to run them
against the archived files.
