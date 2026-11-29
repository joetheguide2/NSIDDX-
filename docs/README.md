# Documentation

Detailed design notes for the implementation. For the paper-oriented map, see
the repository [`README.md`](../README.md).

| Document | Contents |
|---|---|
| [`architecture.md`](architecture.md) | Data sources, module dependencies, DDx and rare-scan pipelines |
| [`scoring.md`](scoring.md) | Matrix and hybrid formulas, worked example, score interpretation |
| [`scoring_spec.typ`](scoring_spec.typ) | Full mathematical specification in Typst (compile to PDF) |
| [`symptom_resolution.md`](symptom_resolution.md) | Extraction, HPO/disease resolution chains, known failure modes |
| [`commands_and_prompts.md`](commands_and_prompts.md) | The three system prompts, command semantics, output formats |
| [`graph_rendering.md`](graph_rendering.md) | Negation-retaining graph: node types, edge types, PrimeKG weights |
| [`all_disease_scanning.md`](all_disease_scanning.md) | `/ddx_mondo`, `/ddx_kg` and matrix variants |
| [`data/data_counts.md`](data/data_counts.md) | Counts and provenance for the HPO, MONDO, and PrimeKG data |
| [`data/primekg_data_quality.md`](data/primekg_data_quality.md) | Known PrimeKG phenotype-quality problems |
| [`archive/implementation_plan_v2.md`](archive/implementation_plan_v2.md) | Historical v2 implementation plan (superseded) |
| [`archive/profile_coverage_notes.md`](archive/profile_coverage_notes.md) | Earlier profile-coverage notes |

## Compiling the scoring specification

```bash
typst compile docs/scoring_spec.typ docs/scoring_spec.pdf
```

## A note on counts

Several documents predate the final MONDO merge. The paper's runtime figures
(10,786 disease profiles, 11,525 annotated HPO terms) describe the
`data/mondo/` bundle you build locally; raw, pre-merge figures (12,974
OMIM/ORPHA profiles) describe `data/hpo_data_final/`. No data is included in
the repository. Appendix C of the paper calls out this distinction.
