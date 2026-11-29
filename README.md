# NSIDDx

Code and reproduction pipeline for:

> **NSIDDx: A Design Framework for Neuro-Symbolic, Practitioner-First
> Differential Diagnosis in Low-Resource Settings**
> Aarav Singh · arXiv:2609.00256 · [paper PDF](paper/2609.00256v2.pdf)

NSIDDx is an offline, clinician-in-the-loop differential diagnosis pipeline. It
combines LLM clinical reasoning with a deterministic symbolic layer over
HPO/MONDO phenotype profiles and PrimeKG, using:

- **ternary symptom encoding** (`+1` present, `-1` denied, `0` unrecorded),
- **contradiction-sensitive scoring** (matrix + hybrid, against two independent
  knowledge sources),
- **propositional-logic audit strings**,
- a **negation-retaining phenotype graph**, and
- a **practitioner override loop** (`/add_symptom`, `/remove_symptom`, …).

This repository is organised so that a reader arriving from the paper can go
directly from a claim or figure to the code that produced it.

> **No data is included.** The pipeline is public, but every ontology,
> knowledge graph, evaluation cohort, and result file must be supplied by you.
> See [Data: what you need to supply](#data-what-you-need-to-supply).

---

## Start here

| If you want to… | Go to |
|---|---|
| Read the paper | [`paper/2609.00256v2.pdf`](paper/2609.00256v2.pdf) |
| Run the interactive system | [`nsiddx/`](nsiddx/) — `uv run python -m nsiddx` |
| Reproduce the paper's tables | [`eval/paper/`](eval/paper/) — `uv run python eval/paper/compute_tables.py` |
| Inspect the expected result-file schema | [`eval/paper/runs/`](eval/paper/runs/) |
| Find the expected cohort layout | [`eval/paper/cohorts/`](eval/paper/cohorts/) |
| Reproduce the sarcoidosis case study | [`eval/case_study/`](eval/case_study/) |
| Review earlier analysis methodology | [`eval/old_runs/`](eval/old_runs/) |
| Build/supply the knowledge bundle | [`scripts/`](scripts/) + [`data/README.md`](data/README.md) |
| Understand the scoring maths | [`docs/scoring.md`](docs/scoring.md) and [`docs/scoring_spec.typ`](docs/scoring_spec.typ) |
| Find legacy / superseded code | [`old_scripts/`](old_scripts/) |

---

## Repository layout

```text
NSIDDX-/
├── paper/                     Paper PDF
├── nsiddx/                    The implementation (importable package)
│   ├── cli.py                 CLI, commands, prompts, state, PL generation
│   ├── llm_client.py          OpenAI-compatible local LLM client
│   ├── hpo_loader.py          HPO/MONDO + PrimeKG data access singleton
│   ├── symptom_extractor.py   MedSpaCy extraction + HPO resolution
│   ├── symbolic_engine.py     Matrix/hybrid scoring, all-disease ranking, FOL
│   ├── scanner.py             ZebraMap/FAISS rare-disease scanner
│   ├── graph_engine.py        Negation-retaining phenotype graph
│   └── paths.py               Single source of truth for data paths
├── scripts/                   Data builds + reproducibility helpers
├── eval/
│   ├── evaluate.py            Live per-case evaluation harness
│   ├── paper/
│   │   ├── cohorts/           Put your CUPCase cohorts here (not included)
│   │   ├── runs/              Put your per-case result CSVs here (not included)
│   │   └── compute_tables.py  Recomputes Tables 3–6 from your result CSVs
│   ├── analysis/              Coverage / KB-signal methodology
│   ├── old_runs/              Earlier-run methodology notes
│   └── case_study/            Sarcoidosis override walkthrough
├── data/
│   ├── mondo/                 Runtime bundle you build/supply
│   ├── raw/                   Raw ontologies you download
│   ├── cache/                 Runtime caches (gitignored)
│   ├── mappings/              Local UMLS crosswalk (gitignored)
│   └── README.md              Required data layout + build steps
├── docs/                      Architecture, scoring, prompts, graph, data notes
├── old_scripts/               Superseded code + legacy analysis scripts
├── pyproject.toml
└── uv.lock
```

---

## Quick start

Requirements: Python 3.12+, [uv](https://docs.astral.sh/uv/), and a local
OpenAI-compatible LLM server serving the quantised Qwen model described in the
paper.

```bash
uv sync

# No data is bundled. Either fetch/build the public ontologies:
bash scripts/fetch_sources.sh
uv run python scripts/build_hpo_data.py
uv run python scripts/build_mondo_bundle.py
# ...and supply PrimeKG / ZebraMap / your own cohorts as described in data/README.md

uv run python scripts/check_data.py   # reports what is present/missing
uv run python -m nsiddx
```

By default the client calls `http://localhost:8080/v1` with model name `qwen`
(see `nsiddx/llm_client.py`). Override the endpoint with:

```bash
export MEDMO_BASE_URL=http://localhost:8080/v1
```

The core CLI needs a runtime bundle in `data/mondo/`. PrimeKG scoring, graph
edges, and the rare-disease scanner additionally need `data/kg.feather` and
`data/shareable/`. None of these are distributed here; see
[`data/README.md`](data/README.md).

### CLI pipeline

```text
Chat → /summarise_chat → /ddx → /extract_symptoms → /score → /ask
                              → /rare_disease_scan → /score_rare
```

| Command | What it does |
|---|---|
| `/patient <name> [symptoms]` | Set patient name and initial symptoms |
| `/summarise_chat` | Summarise the conversation |
| `/ddx` | Generate the differential diagnosis |
| `/extract_symptoms` | Extract present + denied symptoms → HPO IDs |
| `/score` | Score DDx diseases (4 scores per disease) |
| `/score_kg` | PrimeKG-only scoring of DDx diseases |
| `/ddx_mondo`, `/ddx_kg` | Scan the whole KB by hybrid score |
| `/ddx_mondo_matrix`, `/ddx_kg_matrix` | Scan the whole KB by matrix score |
| `/ask` | Ranked clarifying questions |
| `/rare_disease_scan` | FAISS rare-disease search |
| `/score_rare` | Score rare candidates through the matrix pipeline |
| `/graph` | Render the phenotype graph |
| `/fol`, `/llm_fol`, `/extract_fol` | PL audit-string variants |
| `/add_symptom`, `/add_absent_symptom`, `/delete_symptom` (`/remove_symptom`) | Practitioner override |
| `/add_ddx`, `/remove_ddx` | Candidate override |
| `/check [field]` | Show current state |

Each `/score` run reports four independent scores:

| Column | Type | Range | Meaning |
|---|---|---|---|
| `HPO_m` | Matrix | [-1, 1] | Full HPO profile fit; penalises contradictions |
| `KG_m` | Matrix | [-1, 1] | PrimeKG fit; no explicit negatives in KG |
| `HPO_h` | Hybrid | [0, 1] | HPO coverage of the patient's present findings |
| `KG_h` | Hybrid | [0, 1] | PrimeKG coverage of the patient's present findings |

---

## Reproducing the paper

### 1. Recompute tables from your own run outputs

No result files are distributed. Put your per-case CSVs in
`eval/paper/runs/` and run:

```bash
uv run python eval/paper/compute_tables.py
```

The script recomputes Table 3 (accuracy by metric), Table 4 (rare-scanner
contribution), Table 5 (accuracy by extraction quality), and the two
quantitative categories of Table 6. It expects the column schema produced by
`eval/evaluate.py`; see [`eval/paper/README.md`](eval/paper/README.md).

> `eval/evaluate.py` historically wrote `extract_n_present = 0` for every row.
> The compute script recovers counts from the `PRESENT (n):` lines in
> `extract_raw`; make sure your run output contains that log.

### 2. Re-run the live pipeline

Live evaluation needs a runtime bundle, the rare-scanner assets, a local LLM,
and a CUPCase cohort that you supply. Start the LLM server, then:

```bash
uv run python eval/evaluate.py \
  /path/to/your/cup_500.parquet \
  /path/to/your/results/cup_500_qwen9b_semantic
```

The harness writes `<stem>.csv`, checkpoints every case, and resumes if rerun.
Live runs will not be bit-identical to the paper: generation uses temperature
0.7 and the paper's numbers come from a specific Qwen3.5-9B IQ4_XS build on
consumer hardware.

### Expected cohort paths

These are naming conventions only; the files are **not included**:

| Role | Suggested path |
|---|---|
| CUP — 500-case random sample | `eval/paper/cohorts/cup_500_random.parquet` |
| WELL — 250-case exact-match sample | `eval/paper/cohorts/well_250_exact.parquet` |
| Full CUPCase corpus (3,562 cases) | `eval/paper/cohorts/cupcase_full_3562.parquet` |
| CUP per-case results | `eval/paper/runs/part_1_qwen9b_semantic.csv` |
| WELL per-case results | `eval/paper/runs/exact_qwen9b_semantic.csv` |

Supply these from CUPCase and your own evaluation runs. Earlier-run methodology
notes remain in [`eval/old_runs/`](eval/old_runs/), but the old run files are
not included.

---

## Paper → code map

| Paper section | Code / artefact |
|---|---|
| §3 System architecture, Figure 1 | [`nsiddx/cli.py`](nsiddx/cli.py), [`docs/architecture.md`](docs/architecture.md) |
| §3.1 History taking | `INTERVIEW_SYSTEM_PROMPT` + `handle_chat()` in [`nsiddx/cli.py`](nsiddx/cli.py) |
| §3.2 Symptom extraction + HPO resolution | [`nsiddx/symptom_extractor.py`](nsiddx/symptom_extractor.py), [`nsiddx/hpo_loader.py`](nsiddx/hpo_loader.py), [`docs/symptom_resolution.md`](docs/symptom_resolution.md) |
| §3.3 LLM DDx + PL generation | `DDX_SYSTEM_PROMPT`, `_parse_disease_names_from_ddx()`, `cmd_fol()` in [`nsiddx/cli.py`](nsiddx/cli.py); [`nsiddx/llm_client.py`](nsiddx/llm_client.py) |
| §3.4 Ternary-hybrid scoring engine | [`nsiddx/symbolic_engine.py`](nsiddx/symbolic_engine.py), [`docs/scoring.md`](docs/scoring.md), [`docs/scoring_spec.typ`](docs/scoring_spec.typ) |
| §3.5 Negation-retaining graph | [`nsiddx/graph_engine.py`](nsiddx/graph_engine.py), [`docs/graph_rendering.md`](docs/graph_rendering.md) |
| §3.5 Rare-disease RAG scanner | [`nsiddx/scanner.py`](nsiddx/scanner.py), [`docs/architecture.md`](docs/architecture.md) |
| §3.6 All-disease scanning | `rank_all_mondo_diseases()` / `rank_all_kg_diseases()` in [`nsiddx/symbolic_engine.py`](nsiddx/symbolic_engine.py), [`docs/all_disease_scanning.md`](docs/all_disease_scanning.md) |
| §4 Evaluation setup and metrics | [`eval/evaluate.py`](eval/evaluate.py), [`eval/paper/`](eval/paper/) |
| §4.2–4.4 Results tables | [`eval/paper/compute_tables.py`](eval/paper/compute_tables.py) |
| §5 Failure-mode analysis | [`eval/analysis/`](eval/analysis/), [`eval/old_runs/evaluation_analysis_legacy.md`](eval/old_runs/evaluation_analysis_legacy.md), [`old_scripts/legacy_analysis/`](old_scripts/legacy_analysis/) |
| §6 Sarcoidosis case study | [`eval/case_study/`](eval/case_study/) |
| Appendix A Phenotype graph | [`eval/case_study/`](eval/case_study/) |
| Appendix B Evaluation data | [`eval/paper/`](eval/paper/) — expected layout; supply the data yourself |
| Appendix C Four-score guide | [`docs/scoring.md`](docs/scoring.md) |

---

## Data: what you need to supply

**No data is distributed with this repository.** The pipeline is public; the
data is not. You must supply every source and evaluation file yourself and
comply with its licence.

| What you need | Where to get it | Expected path |
|---|---|---|
| HPO ontology + annotations, MONDO ontology | Public HPO/MONDO downloads | `data/raw/` |
| Runtime ontology bundle | Build with `scripts/` from your raw files | `data/mondo/` |
| PrimeKG knowledge graph | PrimeKG / Harvard Dataverse | `data/kg.feather` |
| ZebraMap FAISS index + metadata | ZebraMap release | `data/shareable/` |
| UMLS → disease mapping | Generate under your UMLS licence | `data/mappings/umls_to_mondo_mapping.json` |
| CUPCase cohorts | CUPCase dataset | `eval/paper/cohorts/` |
| Your evaluation outputs | Run `eval/evaluate.py` | `eval/paper/runs/` |

See [`data/README.md`](data/README.md) for the build order and expected file
names. `scripts/check_data.py` reports what is present and missing.

You are responsible for the terms of HPO, MONDO, HPOA/OMIM/Orphanet/DECIPHER,
PrimeKG, CUPCase, ZebraMap, UMLS, and MedEmbed. The repository does not
redistribute any of those datasets.

---

## Documentation

| File | Contents |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Data sources, module dependencies, both scoring pipelines |
| [`docs/scoring.md`](docs/scoring.md) | Matrix and hybrid formulas with a worked example |
| [`docs/scoring_spec.typ`](docs/scoring_spec.typ) | Full mathematical specification (Typst) |
| [`docs/symptom_resolution.md`](docs/symptom_resolution.md) | Extraction, HPO/disease resolution, failure modes |
| [`docs/commands_and_prompts.md`](docs/commands_and_prompts.md) | System prompts and command behaviour |
| [`docs/graph_rendering.md`](docs/graph_rendering.md) | Phenotype graph nodes, edges, rendering |
| [`docs/all_disease_scanning.md`](docs/all_disease_scanning.md) | Full-KB scan commands |
| [`docs/data/data_counts.md`](docs/data/data_counts.md) | Full HPO/PrimeKG count provenance |
| [`docs/data/primekg_data_quality.md`](docs/data/primekg_data_quality.md) | Known PrimeKG phenotype-quality issues |
| [`docs/README.md`](docs/README.md) | Documentation index |

---

## Status and scope

NSIDDx is a research prototype, not a clinical tool. The paper explicitly
reports no user study or clinical validation. Evaluation covers 750 CUPCase
cases across two cohorts; the full 3,562-case corpus is not included here.

## License

Code is released under the repository [`LICENSE`](LICENSE) (Apache-2.0).

**No data is included in or licensed by this repository.** If you supply or
redistribute data, you are responsible for complying with the terms of HPO,
MONDO, HPOA/OMIM/Orphanet/DECIPHER, PrimeKG, CUPCase, ZebraMap, UMLS, and
MedEmbed. See [`data/README.md`](data/README.md).

## Citation

```bibtex
@article{singh2026nsiddx,
  title  = {NSIDDx: A Design Framework for Neuro-Symbolic, Practitioner-First
            Differential Diagnosis in Low-Resource Settings},
  author = {Singh, Aarav},
  year   = {2026},
  eprint = {2609.00256},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CL}
}
```
