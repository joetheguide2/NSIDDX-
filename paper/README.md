# Paper

`2609.00256v2.pdf` is the camera-ready version of:

> **NSIDDx: A Design Framework for Neuro-Symbolic, Practitioner-First
> Differential Diagnosis in Low-Resource Settings**
> Aarav Singh · arXiv:2609.00256v2 [cs.CL] · 11 Sep 2026

The repository navigation table in the top-level
[`README.md`](../README.md#paper--code-map) maps each paper section to its
code or artefact.

> **Repository policy.** This repository distributes code only. No ontology,
> cohort, result, or case data is included. See
> [`../data/README.md`](../data/README.md) to build or supply your own data.

The reproducibility entry points are:

- **Tables and figures** → [`../eval/paper/`](../eval/paper/)
- **Implementation** → [`../nsiddx/`](../nsiddx/)
- **Data provenance** → [`../data/README.md`](../data/README.md)

## Quick section map

| Section | Artefact |
|---|---|
| §3.1 History taking | `nsiddx/cli.py` (`INTERVIEW_SYSTEM_PROMPT`) |
| §3.2 Extraction + HPO resolution | `nsiddx/symptom_extractor.py`, `nsiddx/hpo_loader.py` |
| §3.3 DDx + PL audit strings | `nsiddx/cli.py` (`DDX_SYSTEM_PROMPT`, `cmd_fol`) |
| §3.4 Scoring engine | `nsiddx/symbolic_engine.py` |
| §3.5 Graph + rare scanner | `nsiddx/graph_engine.py`, `nsiddx/scanner.py` |
| §3.6 All-disease scan | `rank_all_*` in `nsiddx/symbolic_engine.py` |
| §4 Evaluation | `eval/evaluate.py`, `eval/paper/` |
| §5 Failure modes | `eval/analysis/`, `eval/old_runs/` |
| §6 Case study | `eval/case_study/` |
| Appendix B Evaluation data | `eval/paper/` — expected local layout; supply the data yourself |
| Appendix C Scoring detail | `docs/scoring.md` |
