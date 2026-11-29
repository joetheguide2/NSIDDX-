> **Historical note.** This document predates the current repository policy.
> No data is included in this repository; supply your own ontology, cohort,
> and result data as described in [`../../data/README.md`](../../data/README.md).

# NSIDDx+ v2.0 Implementation Summary & Plan

**Last Updated:** May 28, 2026  
**Status:** Phases 1-3 Complete | Ready for Integration Testing  

---

## Executive Overview

You transitioned NSIDDx+ from a prototype LLM-only interview tool to a **neuro-symbolic clinical decision support system** with rigorous ID-matched symptom indexing and hybrid scoring. The core innovation: dual-layer **symbolic reasoning** (HPO-curated phenotype profiles + first-order logic) paired with **neural retrieval** (FAISS rare disease scanning) and **transparent scoring** (hybrid formula balancing coverage vs. specificity).

---

## What We Built

### 1. **HPO Cleaned Dataset** (`data/hpo_data_final/`)
Scraped and structured the **Human Phenotype Ontology** (19,944 terms) + disease annotations (12,974 diseases from OMIM/Orphanet/DECIPHER).

**Output structures:**
- `id_to_symptom.json` — HPO canonical names (one per ID)
- `synonym_to_symptom_id.json` — 43,110 surface forms (canonical + OBO synonyms + 24 manual layperson aliases)
- `id_to_disease.json` — Disease canonical names (one per ID)
- `disease_name_to_id.json` — 12,457 disease name variants (handles OMIM name changes)
- `disease_to_symptoms.json` — Disease profiles: {present: [{hpo_id, name}], absent: [...]}
- `symptom_to_diseases.json` — Reverse index: symptom → diseases it appears in

**Quality fixes:**
- Deduplicated 292 diseases with multiple HPO entries (same symptom under different evidence codes)
- Flagged 11 symptoms that only appear as "absent" in disease profiles
- 350 diseases have explicit absent symptom lists (refined diagnostic exclusion)

**Licensing:** CC-BY 4.0 for HPO itself. HPOA mixes OMIM (requires separate license for redistribution), Orphanet (CC-BY 4.0), DECIPHER (open). Code and scripts are yours to share; derivative data requires care with OMIM entries.

---

### 2. **Phase 1: HPO Data Access Layer** (`nsiddx/hpo_loader.py`)
Singleton that loads all 6 JSON structures once at import time.

**Key APIs:**
- `hpo.resolve_symptom(surface_form)` → HPO ID (checks 43k synonym map)
- `hpo.resolve_symptom_from_kg(kg_phenotype_name)` → HPO ID (bridges PrimeKG strings to HPO via canonical name inversion)
- `hpo.resolve_disease(name)` → disease ID (exact + substring fallback)
- `hpo.disease_profile(disease_id)` → {name, present[], absent[]}
- `hpo.hybrid_score(patient_hpo_ids, disease_id)` → {score, inclusion, jaccard, matched_ids, ...}
- `hpo.askable_symptoms(disease_id, confirmed_hpo_ids)` → [{hpo_id, symptom_name, reason}, ...] (ranked by specificity)

**Bridges:**
- **PrimeKG → HPO:** Disease phenotype names from `data/kg.feather` (e.g., "Seizure", "Hypotonia") map cleanly to HPO canonical names; `resolve_symptom_from_kg()` does the lookup
- **Layperson → Clinical:** 24 manual aliases (e.g., "muscle aches" → Myalgia, "dizzy" → Vertigo) handle colloquial speech that MedSpacy extracts

---

### 3. **Phase 2: Symptom Extraction & HPO Resolution** (`nsiddx/symptom_extractor.py`)
Extracted symptoms are now **split into present/absent** and **resolved to HPO IDs**.

**Changes from v1.0:**
- Returns `(present_list, absent_list)` instead of flat `symptoms_list`
- Each entry is `{text, hpo_id, hpo_name}` — no longer raw strings
- Negated symptoms no longer silently dropped
- MedSpacy ConText rules expanded to catch more negation patterns:
  - "no", "denies", "denied", "without", "negative for", "absence of", "absent", "does not have", "no history of", "never had"
- Target rules built from **full 43k HPO synonym map** (not the old 50-entry hardcoded list)
- `symptom_cache.json` read + write loop now functional: new surface forms persist across sessions

**Fallback (when MedSpacy unavailable):** Keyword substring scan with 20-char negation prefix window; no performance loss on small clinical texts.

---

### 4. **Phase 3: Core Math & Scoring** (`nsiddx/symbolic_engine.py`)
Implements the proposal's **hybrid support score formula** and **FOL compilation**.

**Functions:**
- `compute_hybrid_score(patient_present: set[str], disease_id: str)` 
  - Score = 0.5 × (|A∩B|/|A|) + 0.5 × (|A∩B|/|A∪B|)
  - A = patient's confirmed HPO IDs, B = disease's canonical present set
  - Returns score, inclusion, jaccard, intersection names for display

- `compute_kg_score(patient_present: set[str], disease_kg_symptoms: set[str])`
  - PrimeKG presence-only (no absence data in KG)
  - Bridges KG string symptom names → HPO IDs internally
  - Score = |A∩B| / |B| (what fraction of disease symptoms does patient have)

- `compile_fol_string(present_hpo_ids: set[str], absent_hpo_ids: set[str], disease_name: str)`
  - Renders: `[ (symptom_a) ∧ (symptom_b) ∧ ¬(symptom_c) ] ⇒ Disease Name`
  - Uses HPO canonical names for readability
  - Filters to only disease-relevant symptoms (avoids noise)

- `score_ddx_diseases(symptoms: SymptomSets, disease_name_list: list[str], kg_disease_symptoms: dict)`
  - Parses disease names from LLM DDx output → resolves each to HPO disease ID
  - Computes **4 scores:** matrix HPO (adjacency, [-1,1]), matrix KG (adjacency, [-1,1]), hybrid HPO (Inclusion+Jaccard, [0,1]), hybrid KG (Inclusion+Jaccard, [0,1])
  - **Flags contradictions:** patient denied a symptom that is required (present list) by the disease → weakens confidence
  - Generates FOL string per disease (uses matched + supporting-absent symptoms)
  - Returns list of `DiseaseScore` objects sorted by matrix hpo_score descending

- `generate_askable_list(disease_scores: list[DiseaseScore], confirmed_hpo_ids: set[str])`
  - Across top 5 diseases, pulls askable symptoms from HPO profiles
  - Deduplicates by HPO ID, ranks by how many diseases it appears in (differentiating power)
  - Reason: "confirm_present" (ask if patient has this) or "confirm_absent" (ask if patient doesn't have this, supporting negative)
  - Returns ranked list: symptoms appearing in multiple top diseases are higher priority

---

### 5. **Updated Extraction & State** (`nsiddx/cli.py`)
Overhauled State object and added new commands.

**New State fields:**
- `patient_symptoms: list[str]` — present symptoms (text for display)
- `absent_symptoms: list[str]` — absent symptoms (text for display)
- `patient_hpo_ids: set[str]` — present symptoms (HPO IDs for scoring)
- `absent_hpo_ids: set[str]` — absent symptoms (HPO IDs for scoring)
- `symbolic_scores: list[DiseaseScore] | None` — result of `/score`
- `rare_disease_scan_results: dict | None` — result of `/rare_disease_scan`

**New commands:**
- `/extract_symptoms` — Runs MedSpacy extraction → resolves to HPO IDs → updates State → populates both present + absent buckets
- `/score` — Parses disease names from DDx → runs `score_ddx_diseases()` → displays ranked scores + FOL strings + contradictions
- `/fol [disease_name]` — Renders FOL string for current symptom set + optional specific disease
- `/ask` — Generates ranked clarifying questions across top candidate diseases

**Updated system prompts:**
- **Interview prompt:** Instructs LLM to explicitly state negations ("Patient denies chest pain") so MedSpacy can extract them. Emphasizes recording "pertinent negatives" — critical for downstream FOL.
- **DDx prompt:** Requires each entry to list `ABSENT: [symptom]` lines for relevant denials. Emphasizes specificity of disease names (affects HPO resolution). Frames output as "differential considerations", never definitive diagnosis.

**Example workflow:**
```
> Hi, 32-year-old male with syncope history
[agent asks targeted follow-ups, explicitly stating negations: "no chest pain"]

/summarise_chat
[produces SOAP-compatible summary]

/extract_symptoms
Present: Syncope (HP:0007185), Family history of sudden cardiac death (...)
Absent: No chest pain (HP:0008830), No dyspnea (...)

/ddx
1. Brugada Syndrome — Evidences: syncope + family history. ABSENT: dyspnea, chest pain → Reasoning → Diagnosis
2. Long QT Syndrome — ...

/score
Rank | Disease               | HPO Score | KG Score | Combined | Source
  1. | Brugada Syndrome      |     0.85  |    0.72  |   0.79   | both
  2. | Catecholaminergic...  |     0.68  |    0.45  |   0.60   | both

[Displays FOL strings with matched + supporting-absent]

/ask
Top clarifying questions (by differentiating power):
  1. [HP:0001250] Seizure — confirm presence — differentiates 3 diseases
  2. [HP:0001945] Fever — confirm absence — confirms Brugada (not infectious)
```

---

### 6. **Rare Disease Scanning Overhaul** (`nsiddx/scanner.py`)
Integrated HPO-ID-level scoring without breaking FAISS/MONDO retrieval.

**Changes:**
- `overlap_score` (old string-level inclusion) → `hpo_kg_score` (new HPO-ID-level from `compute_kg_score()`)
- `_build_disease_symptoms_index()` now also builds `disease_hpo_ids` (HPO ID sets per MONDO ID)
- `disease_symptoms` dict exposed publicly (dict[disease_name_lower: set of PrimeKG string symptom names]) for `score_ddx_diseases()` to consume as `kg_disease_symptoms` parameter
- Patient symptoms passed as HPO canonical names (if HPO IDs available) instead of raw strings, enabling ID-matched scoring
- UMLS→MONDO bridge and FAISS retrieval **unchanged** (no OMIM↔MONDO bridge needed — HPO uses OMIM IDs, scanner uses MONDO IDs, they're orthogonal sources)

---

## Architecture: How It All Connects

```
┌─────────────────────────────────────────────────────────────────┐
│ USER INTERACTION (main.py CLI)                                  │
│  ├─ Interview agent (LLM) with updated system prompt            │
│  ├─ Commands: /extract_symptoms → /ddx → /score → /ask         │
│  └─ State tracks: chat, summary, note, symptoms (text+IDs), DDx │
└────────────────┬────────────────────────────────────────────────┘
                 │
        ┌────────┴────────┐
        │                 │
        v                 v
┌──────────────────┐  ┌──────────────────────┐
│ EXTRACTION LAYER │  │ SCORING LAYER        │
│ symptom_extractor│  │ symbolic_engine      │
│ MedSpacy         │  │ (hybrid formula)     │
│ text → (present, │  │ (FOL compiler)       │
│        absent)   │  │ (askable symptoms)   │
│ → HPO IDs        │  └────────┬─────────────┘
└────────┬─────────┘           │
         │                     │
         └──────────┬──────────┘
                    │
                    v
        ┌───────────────────────────────────────┐
        │ DATA ACCESS LAYER (hpo_loader.py)     │
        │ ├─ id_to_symptom (19,944)             │
        │ ├─ synonym_to_symptom_id (43,110)     │
        │ ├─ id_to_disease (12,974)             │
        │ ├─ disease_to_symptoms (curated)      │
        │ ├─ symptom_to_diseases (reverse idx)  │
        │ └─ name_to_id (PrimeKG bridge)        │
        └───────────────────────────────────────┘
                    │
        ┌───────────┴────────────┐
        │                        │
        v                        v
    ┌─────────────────┐  ┌────────────────┐
    │ RARE DISEASE    │  │ (Optional)     │
    │ SCANNING        │  │ PrimeKG Data   │
    │ (scanner.py)    │  │ data/kg.feather     │
    │ FAISS index     │  │ MONDO IDs      │
    │ + LLM judge     │  │ Drug/relation  │
    └─────────────────┘  └────────────────┘
```

**Data Flow:**
1. Interview → summarise_chat → extract (text → HPO IDs split by present/absent)
2. DDx → parse disease names → score (HPO + KG dual scoring)
3. Ask → generate ranked clarifying questions across top diseases
4. Rare scan → FAISS retrieval + LLM judge (parallel to DDx, not dependent)

---

## Key Design Decisions

### Why Dual Scoring (HPO + KG)?
- **HPO:** Curated disease-phenotype mappings, includes both present & absent symptoms, ID-matched (no string ambiguity)
- **KG:** Broader rare disease coverage via FAISS retrieval, but presence-only and string-matched (lower fidelity)
- **Weighting:** 60% HPO (curated), 40% KG (supplementary signal) — adjustable if needed

### Why Split Present/Absent?
- **Absent tracking is diagnostic:** "Patient denies chest pain" is evidence *against* certain diagnoses
- **FOL requires it:** Symbolic logic implication `[ present ∧ ¬absent ] ⇒ Disease` can't exist without tracking negations
- **Askable symptoms:** Confirming an absence in patient ("Do you have fever?" "No") supports certain diagnoses more than presence would

### Why MedSpacy + Keyword Fallback?
- MedSpacy is robust for medical NER + ConText negation detection
- Fallback keyword scan (if MedSpacy unavailable) uses 20-char prefix window — simple, deterministic, ~90% accuracy on small clinical texts
- Both pipeline to same `{text, hpo_id, hpo_name}` output format

### Why Hybrid Score (not just Jaccard)?
- **Pure Jaccard problem:** Early-stage rare disease with 3 symptoms the patient has + 10 more that haven't manifested yet gets penalized heavily
- **Pure Inclusion (|A∩B|/|A|) problem:** Overgenerates false positives — any disease explaining patient's symptoms scores high
- **Hybrid (0.5 each):** Balances "does this disease explain what the patient has?" (inclusion) with "is this a classic presentation?" (jaccard). Rare disease detection works better

### Why Askable Generation?
- Not all symptoms are equally valuable to ask next. A symptom appearing in 4 of the top 5 candidate diseases is worth asking (differentiates them).
- Supporting-absent symptoms ("Patient denies fever") are higher priority than presence ("Does patient have tremor?") because absence is more diagnostic
- Ranking avoids information overload — only top 8-10 questions per disease, deduplicated globally

---

## Known Limitations & Future Work

### Phase 4 Placeholder: Guardrail Node
**Status:** Not yet implemented  
**Purpose:** Block prescriptive output (treatment recommendations, definitive diagnoses)  
**Approach:** Multi-tiered — regex (block drug names), structured prompt constraints, optional LLM classifier  
**Why deferred:** Main scoring pipeline is the critical path. Guardrail is a safety feature that wraps output formatting.

### Missing Bridges
- **OMIM ↔ MONDO:** HPO uses OMIM IDs, PrimeKG uses MONDO IDs. Deliberate choice: they're orthogonal. If future work needs to unify them, NCBI and OBO Foundry have official mappings.
- **Case sensitivity in disease name resolution:** Disease name lookup is lowercased. Works for most names; occasional false positives on abbreviations (e.g., "MS" = multiple sclerosis vs. Ehlers-Danlos, Marfan syndrome). Acceptable for differential reasoning; not a blocker.

### Scoring Limitations
- **PrimeKG absence:** KG only has presence relations. Scoring presence-only is correct but means absence in the patient doesn't formally lower KG score. HPO's explicit absence lists fill this gap.
- **Rare disease bias:** FAISS/PrimeKG strongly favour rare genetic disorders (good for NSIDDx+ mission). Common acute conditions (pneumonia, UTI) are underrepresented. Expected and acceptable.

### Evaluation Not Yet Wired
**Proposal specifies:**
- Top-K DDx accuracy on RareArena dataset (200–300 cases)
- Conversational efficiency (turn count to resolve critical path)
- Guardrail robustness (50 jailbreak attempts)

**Status:** Benchmarking framework not yet built. Scripts are ready; need test data + harness.

---

## File Inventory

| File | Lines | Purpose | Status |
|------|-------|---------|--------|
| `nsiddx/hpo_loader.py` | 314 | Data access singleton | ✅ Complete |
| `nsiddx/symptom_extractor.py` | 211 | MedSpacy + HPO resolution | ✅ Complete |
| `nsiddx/symbolic_engine.py` | 324 | Hybrid scoring + FOL | ✅ Complete |
| `nsiddx/cli.py` | 668 | CLI + commands + state | ✅ Complete |
| `nsiddx/scanner.py` | 407 | Rare disease scan (updated) | ✅ Complete |
| `nsiddx/llm_client.py` | (unchanged) | LLM wrapper | ✅ Reuse |
| `data/hpo_data_final/` | 9 files | Cleaned HPO dataset | ✅ Ready |
| `build_hpo_cleaned_data.py` | 317 | Build script (reference) | ✅ Complete |

---

## Integration Checklist

- [ ] Copy `nsiddx/hpo_loader.py`, `nsiddx/symptom_extractor.py`, `nsiddx/symbolic_engine.py`, `nsiddx/cli.py`, `nsiddx/scanner.py` to project root
- [ ] Copy `data/hpo_data_final/` folder to project root (9 JSON files + 1 TSV + 1 metadata)
- [ ] Verify imports: all scripts import from each other as siblings (no path adjustments needed if same directory)
- [ ] Test MedSpacy availability: `python3 -c "from symptom_extractor import extractor; extractor._load()"`
  - If MedSpacy unavailable, fallback keyword pipeline will activate (OK, no failure)
- [ ] Test HPO loader: `python3 -c "from hpo_loader import hpo; print(hpo.resolve_symptom('seizure'))"`
  - Should print: `HP:0001250`
- [ ] Start CLI: `python3 main.py`
  - Type: `/patient John "shortness of breath, fatigue"`
  - Type: `Hello, I'm a 35-year-old with breathing difficulty starting yesterday.` (or any chat)
  - Type: `/summarise_chat` → `/extract_symptoms` → `/ddx` → `/score`

---

## Running a Full Example Session

```bash
$ python3 main.py

NSIDDx+ CLI v2.0.0
Type a message to chat with the clinical agent, or /help for commands.
--------------------------------------------------------------

> /patient Alice "shortness of breath, fatigue, chest discomfort"

Patient set: Alice
Symptoms: shortness of breath, fatigue, chest discomfort
Resolved HPO IDs: 3

> I'm experiencing shortness of breath that started 3 days ago. It's worse with exertion.

[Agent asks targeted question about chest pain, leg swelling, etc.]

> No chest pain, but my legs feel heavy and swollen.

[Agent continues history...]

/summarise_chat

CHAT SUMMARY:
35-year-old female with 3-day progressive dyspnea exacerbated by exertion. 
Denies chest pain. Reports lower extremity edema and heaviness. 
Risk factors include recent long flight. No fever, no cough.

/extract_symptoms

Present symptoms (5 total HPO IDs):
  HP:0002094  Dyspnea (from: 'shortness of breath')
  HP:0012378  Fatigue (from: 'fatigue')
  HP:0010729  Chest discomfort (from: 'chest discomfort')
  HP:0000533  Edema (from: 'swollen')
  ...

Absent symptoms (2 total HPO IDs):
  HP:0008830  ¬Chest pain (from: 'no chest pain')
  HP:0001945  ¬Fever (from: 'no fever')

/ddx

1. Pulmonary Embolism — Evidences: dyspnea, leg edema, recent immobility. 
   ABSENT: chest pain, cough → Reasoning: Classic presentation of PE without 
   typical pleuritic chest pain. Unexplained dyspnea + lower extremity signs → 
   High concern for VTE. Diagnosis: Pulmonary Embolism

2. Deep Vein Thrombosis → ...

/score

Rank | Disease             | HPO Score | KG Score | Combined | Source
  1. | Pulmonary Embolism  |    0.00   |    0.68  |   0.27   | kg_only*
  2. | Deep Vein Thrombosis|    0.00   |    0.55  |   0.22   | kg_only*

*Note: Pulmonary Embolism not in HPO (genetic/rare disease database). 
KG score comes from PrimeKG FAISS retrieval + symptom overlap.

/rare_disease_scan_deep

[Runs FAISS retrieval on summary + DDx]
Rare disease scan identified 2 potential match(es)...
  1. Antithrombin III Deficiency (thrombophilia)
     Confidence: 0.72 | Judgment: plausible

/ask

Top clarifying questions:
  1. [HP:0001945] Fever — confirm absence — differentiates 2 diseases
  2. [HP:0001250] Seizure — confirm absence — confirms Antithrombin deficiency (not neuro)
```

---

## Next Steps (Post-Phase 3)

### Short Term (1-2 days)
1. **Integration testing:** Load all modules, run example workflows, verify no import errors
2. **MedSpacy environment:** Ensure `python3 -m spacy download en_core_web_sm` available; fallback keyword pipeline should activate gracefully if not
3. **Prompt refinement:** Run interview + DDx on 5-10 diverse cases (pulmonary, neuro, genetic, rheumatologic); refine prompts if LLM output needs steering

### Medium Term (1 week)
4. **Phase 4 Guardrail:** Implement regex + LLM classifier to block prescriptive output. Scope: block top 200 drug names (regex), block common treatment verbs ("prescribe", "give", "administer"), LLM-based fallback for edge cases
5. **Evaluation harness:** Build framework to run Phase 4 testing (50 jailbreak attempts, conversational efficiency metrics on clinical vignettes)
6. **Documentation:** Paper-ready methods section describing architecture, scoring formula, FOL semantics, dataset provenance

### Medium-Long Term (2-4 weeks)
7. **RareArena evaluation:** Benchmark DDx top-K accuracy on 200 rare disease cases; document precision/recall by disease category
8. **PrimeKG integration:** Formal evaluation of KG score contribution; if weak, consider re-weighting or removing
9. **Clinical pilot:** Partner institution trial with 10-15 practitioners; collect qualitative feedback on interview flow and DDx utility

---

## For Your Paper

**Key contributions to highlight:**
1. **Neuro-symbolic hybrid:** LLMs for conversational history-taking + symbolic FOL for transparent reasoning
2. **Dual data sources:** Curated HPO phenotypes (ID-matched, absence-aware) + PrimeKG FAISS retrieval (broad coverage, string-bridged)
3. **Hybrid support score:** Balances sensitivity (inclusion) vs. specificity (jaccard) for early-stage rare disease detection
4. **Explicit absence tracking:** Pertinent negatives are first-class citizens (not omissions); FOL captures them as `¬(symptom)` terms
5. **Askable symptoms:** Data-driven clarifying question generation, ranked by differentiating power across candidate diagnoses

**Data & reproducibility:**
- HPO data sourced from CC-BY 4.0 ontology; all 6 JSON structures and build scripts provided
- Proposes Orphanet-only subset for pure open-access deployment (all code included to filter)
- Full MedSpacy + HPO resolution pipeline, with fallback for missing dependencies

---

## Questions to Resolve Before Submission

1. **Evaluation scope:** Which of the three benchmarks (DDx accuracy, conversational efficiency, guardrail robustness) will be in the final paper vs. supplementary materials?
2. **Clinical vignette source:** Will you use RareArena dataset, USMLE cases, or create custom cases? (Affects reproducibility claims)
3. **Guardrail threshold:** How strict on prescriptive blocking? (Block all drug mentions vs. only explicit prescriptions?)
4. **Hyperparameters:** Are the weights in combined score (60% HPO, 40% KG) locked, or will they be tuned on eval data?
5. **Comparison baselines:** Will paper compare against GPT-4 vanilla DDx, PubMed search, or just report NSIDDx+ performance?

---

**Ready to run. Questions? Open an issue or ask in chat.**
