# Old runs — methodology notes

**No result files, cohorts, or checkpoints are included.** Earlier run data is
not distributed. This directory holds notes about the exploratory analyses that
preceded the final paper evaluation.

`evaluation_analysis_legacy.md` describes an earlier substring-focused analysis
of qwen-9B/qwen-4B runs. It is retained as methodology/context, not as
reproducible data. To rerun anything here, supply your own model outputs in the
same schema described in [`../paper/README.md`](../paper/README.md), and place
them in a local working directory.

The scripts that produced the earlier analyses are preserved in
[`../../old_scripts/legacy_analysis/`](../../old_scripts/legacy_analysis/).
They target the older result-column schema (`hpo_*`, `rare_score_*`) and are
historical references, not turnkey scripts.
