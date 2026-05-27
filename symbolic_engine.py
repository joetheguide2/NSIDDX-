"""
symbolic_engine.py — Phase 3
==============================
Core math and logic layer for NSIDDx+.

Responsibilities:
  1. compute_hybrid_score()   — HPO-ID-level hybrid support score
  2. compute_kg_score()       — PrimeKG presence-only score (alternate signal)
  3. compile_fol_string()     — human-readable FOL implication string
  4. score_ddx_diseases()     — score a list of disease names from DDx output
  5. generate_askable_list()  — ranked clarifying questions across top diseases

All scoring operates on HPO ID sets, not raw strings.
PrimeKG string names are bridged to HPO IDs via hpo.resolve_symptom_from_kg().
"""

from __future__ import annotations
from dataclasses import dataclass, field


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class SymptomSets:
    """
    The two symptom sets that drive all scoring and FOL generation.
    Both contain HPO IDs.
    """
    present: set[str] = field(default_factory=set)   # confirmed present
    absent:  set[str] = field(default_factory=set)   # explicitly denied


@dataclass
class DiseaseScore:
    """
    Full scoring result for one candidate disease.
    """
    disease_id:          str
    disease_name:        str
    hpo_score:           float          # hybrid score against HPO profile
    kg_score:            float          # presence-only score against PrimeKG
    combined_score:      float          # weighted combination
    inclusion:           float
    jaccard:             float
    matched_symptoms:    list[str]      # HPO names confirmed by patient
    contradicted:        list[str]      # HPO names patient explicitly denied
                                        # that the disease REQUIRES (present list)
    fol_string:          str
    askable:             list[dict]     # [{hpo_id, symptom_name, reason}]
    source:              str            # "hpo", "kg", "both"


# ---------------------------------------------------------------------------
# Core score functions
# ---------------------------------------------------------------------------

def compute_hybrid_score(
    patient_present: set[str],
    disease_id: str,
) -> dict:
    """
    Score(A, B) = 0.5 * Inclusion(A,B) + 0.5 * Jaccard(A,B)

    A = patient_present (HPO IDs confirmed present)
    B = disease present HPO IDs from HPO canonical profile

    Inclusion = |A∩B| / |A|   — how much of what the patient has is explained
    Jaccard   = |A∩B| / |A∪B| — how complete the presentation is vs the full profile

    Returns the same dict structure as hpo.hybrid_score() for consistency.
    """
    from hpo_loader import hpo
    return hpo.hybrid_score(patient_present, disease_id)


def compute_kg_score(
    patient_present: set[str],
    disease_kg_symptoms: set[str],
) -> dict:
    """
    PrimeKG presence-only score.

    PrimeKG only has disease_phenotype_positive relations, so we use
    inclusion only (not Jaccard) — penalising by missing symptoms would
    be unfair when the data source doesn't encode them.

    kg_symptom strings (PrimeKG y_name) are bridged to HPO IDs first.
    Unresolvable strings are dropped from B.

    Score = |A∩B| / |B|   (what fraction of KG disease symptoms does patient have)

    Returns {score, intersection_ids, intersection_names, b_size, b_resolved}
    """
    from hpo_loader import hpo

    # Bridge PrimeKG string names to HPO IDs
    B = hpo.kg_symptoms_to_ids(list(disease_kg_symptoms))
    A = patient_present

    if not B:
        return {"score": 0.0, "intersection_ids": [], "intersection_names": [],
                "b_size": 0, "b_resolved": 0}

    intersection = A & B
    score = round(len(intersection) / len(B), 4)

    return {
        "score":              score,
        "intersection_ids":   sorted(intersection),
        "intersection_names": [hpo.symptom_name(h) for h in sorted(intersection)],
        "b_size":             len(disease_kg_symptoms),
        "b_resolved":         len(B),
    }


def compile_fol_string(
    present_hpo_ids: set[str],
    absent_hpo_ids:  set[str],
    disease_name:    str,
) -> str:
    """
    Compiles a human-readable First-Order Logic implication string.

    Format:
        [ (symptom_a) ∧ (symptom_b) ∧ ¬(symptom_c) ] ⇒ Disease Name

    Uses HPO canonical names for readability.
    Only symptoms relevant to the disease are included — the full
    patient absent set is filtered to symptoms in the disease's
    canonical profile to avoid noise.
    """
    from hpo_loader import hpo

    present_terms = sorted(hpo.symptom_name(h) for h in present_hpo_ids)
    absent_terms  = sorted(hpo.symptom_name(h) for h in absent_hpo_ids)

    fol_present = " ∧ ".join(f"({t})" for t in present_terms)
    fol_absent  = " ∧ ".join(f"¬({t})" for t in absent_terms)

    if fol_present and fol_absent:
        body = f"{fol_present} ∧ {fol_absent}"
    elif fol_present:
        body = fol_present
    elif fol_absent:
        body = fol_absent
    else:
        body = "∅"

    return f"[ {body} ] ⇒ {disease_name}"


# ---------------------------------------------------------------------------
# Disease scoring from DDx output
# ---------------------------------------------------------------------------

def score_ddx_diseases(
    symptoms: SymptomSets,
    disease_name_list: list[str],
    kg_disease_symptoms: dict[str, set[str]] | None = None,
    hpo_weight: float = 0.6,
    kg_weight:  float = 0.4,
) -> list[DiseaseScore]:
    """
    Given extracted symptom sets and a list of disease name strings
    (typically parsed from the LLM DDx output), resolve each disease
    to its HPO profile and score it.

    kg_disease_symptoms: optional dict of {disease_name_lower: set of kg symptom strings}
                         passed in from scanner.py's disease_symptoms index.
                         If None or a disease isn't found, kg_score defaults to 0.

    hpo_weight + kg_weight should sum to 1.0.
    HPO weight is higher because HPO profiles are curated and ID-matched.
    KG weight is supplementary — presence-only, string-bridged.

    Returns list of DiseaseScore sorted by combined_score descending.
    """
    from hpo_loader import hpo

    results = []

    for name in disease_name_list:
        # Resolve disease name to HPO disease ID
        disease_id = hpo.resolve_disease(name)

        # --- HPO scoring ---
        if disease_id:
            hpo_result   = compute_hybrid_score(symptoms.present, disease_id)
            hpo_score    = hpo_result["score"]
            inclusion    = hpo_result["inclusion"]
            jaccard      = hpo_result["jaccard"]
            matched_ids  = set(hpo_result["intersection_ids"])
            matched_names = hpo_result["intersection_names"]
            d_name       = hpo.disease_name(disease_id)
            source       = "hpo"

            # Contradiction check: patient explicitly denies symptoms
            # that are in the disease's present list — weakens confidence
            disease_present = hpo.disease_present_ids(disease_id)
            contradicted_ids = symptoms.absent & disease_present
            contradicted_names = [hpo.symptom_name(h) for h in contradicted_ids]

            # Absent symptoms from HPO profile that patient also denies
            # (these SUPPORT the diagnosis — HPO says they're absent, patient confirms)
            disease_absent = hpo.disease_absent_ids(disease_id)
            # Supporting absences = patient absent ∩ disease absent
            # (not used in score, but useful for FOL)
            supporting_absent = symptoms.absent & disease_absent

            # FOL: use matched present symptoms + supporting absent symptoms
            fol = compile_fol_string(
                present_hpo_ids = matched_ids,
                absent_hpo_ids  = supporting_absent,
                disease_name    = d_name,
            )

            # Askable symptoms
            askable = hpo.askable_symptoms(
                disease_id,
                confirmed_hpo_ids=symptoms.present | symptoms.absent,
            )
        else:
            # Disease not in HPO — no HPO scoring possible
            hpo_score    = 0.0
            inclusion    = 0.0
            jaccard      = 0.0
            matched_names = []
            contradicted_names = []
            d_name       = name
            disease_id   = ""
            source       = "kg_only"
            fol          = f"[ ∅ ] ⇒ {name}"
            askable      = []

        # --- KG scoring ---
        kg_score = 0.0
        if kg_disease_symptoms:
            kg_syms = kg_disease_symptoms.get(name.lower(), set())
            if kg_syms:
                kg_result = compute_kg_score(symptoms.present, kg_syms)
                kg_score  = kg_result["score"]
                if source == "hpo":
                    source = "both"
                else:
                    source = "kg_only"

        # Combined score
        combined = round(hpo_weight * hpo_score + kg_weight * kg_score, 4)

        results.append(DiseaseScore(
            disease_id        = disease_id,
            disease_name      = d_name,
            hpo_score         = hpo_score,
            kg_score          = kg_score,
            combined_score    = combined,
            inclusion         = inclusion,
            jaccard           = jaccard,
            matched_symptoms  = matched_names,
            contradicted      = contradicted_names,
            fol_string        = fol,
            askable           = askable,
            source            = source,
        ))

    results.sort(key=lambda x: x.combined_score, reverse=True)
    return results


# ---------------------------------------------------------------------------
# Askable symptom list across multiple candidate diseases
# ---------------------------------------------------------------------------

def generate_askable_list(
    disease_scores: list[DiseaseScore],
    confirmed_hpo_ids: set[str],
    top_diseases: int = 5,
    questions_per_disease: int = 4,
) -> list[dict]:
    """
    Generates a ranked, deduplicated list of clarifying questions
    across the top candidate diseases.

    Logic:
    - For each top disease, pull askable symptoms from HPO profile
    - A symptom that appears as askable across multiple diseases is
      more valuable (asking it differentiates between them)
    - Deduplicate by HPO ID, ranking by number of diseases it appears in

    Returns list of {hpo_id, symptom_name, reason, differentiates_diseases,
                     disease_names} sorted by differentiating power.
    """
    from hpo_loader import hpo

    # Count how many top diseases each unasked symptom appears in
    symptom_disease_map: dict[str, dict] = {}

    for ds in disease_scores[:top_diseases]:
        if not ds.disease_id:
            continue
        askable = hpo.askable_symptoms(
            ds.disease_id,
            confirmed_hpo_ids=confirmed_hpo_ids,
            top_n=questions_per_disease,
        )
        for entry in askable:
            hid = entry["hpo_id"]
            if hid not in symptom_disease_map:
                symptom_disease_map[hid] = {
                    "hpo_id":               hid,
                    "symptom_name":         entry["symptom_name"],
                    "reason":               entry["reason"],
                    "differentiates_count": 0,
                    "disease_names":        [],
                }
            symptom_disease_map[hid]["differentiates_count"] += 1
            symptom_disease_map[hid]["disease_names"].append(ds.disease_name)

    ranked = sorted(
        symptom_disease_map.values(),
        key=lambda x: (-x["differentiates_count"], x["symptom_name"]),
    )
    return ranked
