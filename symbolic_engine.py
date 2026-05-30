"""
symbolic_engine.py — Phase 3
==============================
Core math and logic layer for NSIDDx+.

Responsibilities:
  1. compute_hybrid_score()   — HPO-ID-level hybrid support score
  2. compute_kg_score()       — PrimeKG hybrid score (same formula)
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
    disease_name:        str           # HPO-resolved name (or query fallback)
    query_name:          str           # original name from DDx/manual list
    kg_name:             str           # PrimeKG-resolved disease name (or "")
    hpo_score:           float         # matrix score against HPO profile [-1, 1]
    kg_score:            float         # matrix score against PrimeKG [-1, 1]
    hpo_hybrid:          float         # hybrid score against HPO profile [0, 1]
    kg_hybrid:           float         # hybrid score against PrimeKG [0, 1]
    inclusion:           float
    jaccard:             float
    matched_symptoms:    list[str]     # HPO names confirmed by patient
    contradicted:        list[str]     # HPO names patient explicitly denied
                                       # that the disease REQUIRES (present list)
    fol_string:          str
    askable:             list[dict]    # [{hpo_id, symptom_name, reason}]
    source:              str           # "hpo", "kg", "both"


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
    PrimeKG hybrid score using the same formula as HPO hybrid_score:

    Score(A, B) = 0.5 * Inclusion(A,B) + 0.5 * Jaccard(A,B)

    where A = patient_present (HPO IDs), B = disease KG symptoms (bridged to HPO IDs).

    Inclusion = |A∩B| / |A|   — fraction of patient symptoms explained
    Jaccard   = |A∩B| / |A∪B| — overlap relative to combined set

    kg_symptom strings (PrimeKG y_name) are bridged to HPO IDs first.
    Unresolvable strings are dropped from B.

    Returns {score, inclusion, jaccard, intersection_ids, intersection_names,
             a_size, b_size, b_resolved}
    """
    from hpo_loader import hpo

    # Bridge PrimeKG string names to HPO IDs
    B = hpo.kg_symptoms_to_ids(list(disease_kg_symptoms))
    A = patient_present

    if not A or not B:
        return {"score": 0.0, "inclusion": 0.0, "jaccard": 0.0,
                "intersection_ids": [], "intersection_names": [],
                "a_size": len(A), "b_size": len(disease_kg_symptoms),
                "b_resolved": len(B)}

    intersection = A & B
    union = A | B
    inclusion = len(intersection) / len(A)
    jaccard = len(intersection) / len(union)
    score = round(0.5 * inclusion + 0.5 * jaccard, 4)

    return {
        "score":              score,
        "inclusion":          round(inclusion, 4),
        "jaccard":            round(jaccard, 4),
        "intersection_ids":   sorted(intersection),
        "intersection_names": [hpo.symptom_name(h) for h in sorted(intersection)],
        "a_size":             len(A),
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
# Fuzzy KG symptom lookup
# ---------------------------------------------------------------------------

def _fuzzy_kg_symptom_lookup(
    query_name: str,
    kg_disease_symptoms: dict[str, set[str]],
) -> set[str]:
    """
    Look up PrimeKG symptom data for a disease name.

    Resolution:
      1. Exact key match (query_name.lower())
      2. Substring match against string keys (not x_id keys)
      3. Token overlap (>= 1 shared word) against string keys
    Returns empty set if nothing found.
    """
    key = query_name.lower().strip()

    # 1. Exact
    if key in kg_disease_symptoms:
        return kg_disease_symptoms[key]

    # Build candidate pool of KG name keys (exclude numeric/MONDO x_ids)
    kg_names = {
        k for k in kg_disease_symptoms
        if not k.startswith("MONDO:") and not k.isdigit()
        and not "_" in k
    }

    # 2. Substring
    candidates = []
    for kg_name in kg_names:
        kn = kg_name.lower().strip()
        if key in kn or kn in key:
            candidates.append(kg_name)
    if candidates:
        best = max(candidates, key=len)
        return kg_disease_symptoms[best]

    # 3. Token overlap (>= 1 shared token)
    query_tokens = set(key.split())
    candidates = []
    for kg_name in kg_names:
        kn = kg_name.lower().strip()
        kg_tokens = set(kn.split())
        shared = query_tokens & kg_tokens
        if len(shared) >= 1:
            candidates.append((len(shared), len(kg_name), kg_name))
    if candidates:
        candidates.sort(key=lambda x: (-x[0], x[1]))
        best = candidates[0][2]
        return kg_disease_symptoms[best]

    return set()


# ---------------------------------------------------------------------------
# Disease scoring from DDx output
# ---------------------------------------------------------------------------

def score_ddx_diseases(
    symptoms: SymptomSets,
    disease_name_list: list[str],
    kg_disease_symptoms: dict[str, set[str]] | None = None,
) -> list[DiseaseScore]:
    """
    Given extracted symptom sets and a list of disease name strings
    (typically parsed from the LLM DDx output), resolve each disease
    to its HPO profile and score it.

    This uses the Adjacency Matrix Multiplication approach:
      S = V_p * A
    where:
      - V_p is the patient symptom vector (1 for present, -1 for absent, 0 otherwise)
      - A is the disease adjacency matrix (1 for expected present, -1 for expected absent, 0 otherwise)
      - S is the resulting disease scoring vector

    Returns list of DiseaseScore sorted by hpo_score (descending).
    """
    from hpo_loader import hpo
    import numpy as np

    # 1. Resolve diseases and collect profiles (HPO then KG fallback)
    resolved_diseases = []
    for name in disease_name_list:
        disease_id = hpo.resolve_disease(name)
        in_hpo = disease_id is not None

        # Always try KG resolution for x_id (needed for KG symptom lookup and graph)
        kg_xid = hpo.resolve_disease_kg(name)

        if in_hpo:
            d_name = hpo.disease_name(disease_id)
            d_present = hpo.disease_present_ids(disease_id)
            d_absent = hpo.disease_absent_ids(disease_id)
        else:
            d_name = name
            d_present = set()
            d_absent = set()

        resolved_diseases.append({
            "query_name": name,
            "disease_id": disease_id or kg_xid or "",
            "disease_name": d_name,
            "present_ids": d_present,
            "absent_ids": d_absent,
            "in_hpo": in_hpo,
            "kg_xid": kg_xid,
        })

    # 2. Build Symptom Universe (all unique HPO IDs involved)
    symptom_universe_set = set(symptoms.present) | set(symptoms.absent)
    for rd in resolved_diseases:
        symptom_universe_set.update(rd["present_ids"])
        symptom_universe_set.update(rd["absent_ids"])
    
    # Include symptoms from PrimeKG if available
    kg_disease_symptom_ids = {}
    if kg_disease_symptoms:
        for rd in resolved_diseases:
            kg_syms_raw = set()
            # Try x_id lookup first
            if rd.get("kg_xid") and rd["kg_xid"] in kg_disease_symptoms:
                kg_syms_raw = kg_disease_symptoms[rd["kg_xid"]]
            # Fallback: fuzzy name match
            if not kg_syms_raw:
                kg_syms_raw = _fuzzy_kg_symptom_lookup(rd["query_name"], kg_disease_symptoms)
            if kg_syms_raw:
                kg_sids = hpo.kg_symptoms_to_ids(list(kg_syms_raw))
                kg_disease_symptom_ids[rd["query_name"].lower()] = kg_sids
                symptom_universe_set.update(kg_sids)

    symptom_universe = sorted(list(symptom_universe_set))
    symptom_to_idx = {sid: i for i, sid in enumerate(symptom_universe)}

    N = len(symptom_universe)
    M = len(resolved_diseases)

    if N == 0 or M == 0:
        return []

    # 3. Build Patient Vector V_p (1 for present, -1 for absent, 0 otherwise)
    V_p = np.zeros(N)
    for sid in symptoms.present:
        if sid in symptom_to_idx:
            V_p[symptom_to_idx[sid]] = 1.0
    for sid in symptoms.absent:
        if sid in symptom_to_idx:
            V_p[symptom_to_idx[sid]] = -1.0

    # 4. Build Adjacency Matrix for HPO (A_HPO)
    A_HPO = np.zeros((N, M))
    for j, rd in enumerate(resolved_diseases):
        if rd["in_hpo"]:
            for sid in rd["present_ids"]:
                A_HPO[symptom_to_idx[sid], j] = 1.0
            for sid in rd["absent_ids"]:
                A_HPO[symptom_to_idx[sid], j] = -1.0

    # 5. Build Adjacency Matrix for KG (A_KG)
    A_KG = np.zeros((N, M))
    for j, rd in enumerate(resolved_diseases):
        kg_sids = kg_disease_symptom_ids.get(rd["query_name"].lower(), set()) if kg_disease_symptom_ids else set()
        for sid in kg_sids:
            A_KG[symptom_to_idx[sid], j] = 1.0

    # 6. Compute Scores: S = V_p * A
    S_HPO = np.dot(V_p, A_HPO)
    S_KG = np.dot(V_p, A_KG)

    # 7. Package results
    results = []
    for j, rd in enumerate(resolved_diseases):
        disease_id = rd["disease_id"]
        d_name = rd["disease_name"]

        # Calculate normalization factors
        hpo_profile_size = len(rd["present_ids"]) + len(rd["absent_ids"])
        kg_sids = kg_disease_symptom_ids.get(rd["query_name"].lower(), set())
        kg_profile_size = len(kg_sids)

        # Raw scores
        raw_hpo_score = S_HPO[j]
        raw_kg_score = S_KG[j]

        # Normalized scores (bound to [-1, 1])
        hpo_score_norm = round(raw_hpo_score / max(1, hpo_profile_size), 4) if rd["in_hpo"] else 0.0
        kg_score_norm = round(raw_kg_score / max(1, kg_profile_size), 4) if kg_profile_size > 0 else 0.0

        # Source indicator
        if rd["in_hpo"] and kg_profile_size > 0:
            source = "both"
        elif rd["in_hpo"]:
            source = "hpo"
        elif kg_profile_size > 0:
            source = "kg_only"
        else:
            source = "none"

        # Hybrid scores (Inclusion+Jaccard, always 0-1, present-only)
        A = symptoms.present
        if rd["in_hpo"] and A:
            B = rd["present_ids"]
            inter = A & B
            union = A | B
            hpo_hybrid = round(0.5 * len(inter)/len(A) + 0.5 * len(inter)/len(union), 4) if union else 0.0
        else:
            hpo_hybrid = 0.0
        if kg_sids and A:
            inter = A & kg_sids
            union = A | kg_sids
            kg_hybrid = round(0.5 * len(inter)/len(A) + 0.5 * len(inter)/len(union), 4) if union else 0.0
        else:
            kg_hybrid = 0.0

        # Matched and Contradicted symptoms
        matched_names = []
        contradicted_names = []
        supporting_absent_ids = set()
        matched_present_ids = set()

        for i, sid in enumerate(symptom_universe):
            v_val = V_p[i]
            # HPO matching/contradictions
            if rd["in_hpo"]:
                a_val = A_HPO[i, j]
                if a_val != 0:
                    prod = v_val * a_val
                    if prod > 0:
                        # Match!
                        if v_val == 1:
                            matched_names.append(hpo.symptom_name(sid))
                            matched_present_ids.add(sid)
                        elif v_val == -1:
                            supporting_absent_ids.add(sid)
                    elif prod < 0:
                        # Contradiction!
                        contradicted_names.append(hpo.symptom_name(sid))
            
            # KG matching (applies to all diseases with KG data)
            if kg_profile_size > 0:
                a_val = A_KG[i, j]
                if a_val != 0:
                    prod = v_val * a_val
                    if prod > 0 and v_val == 1:
                        matched_names.append(hpo.symptom_name(sid))
                    elif prod < 0:
                        contradicted_names.append(hpo.symptom_name(sid))

        # FOL Compiler
        if rd["in_hpo"]:
            fol = compile_fol_string(matched_present_ids, supporting_absent_ids, d_name)
            askable = hpo.askable_symptoms(
                disease_id,
                confirmed_hpo_ids=symptoms.present | symptoms.absent
            )
        else:
            fol = f"[ ∅ ] ⇒ {d_name}"
            askable = []

        # Resolve KG name from x_id
        kg_display_name = ""
        if rd.get("kg_xid"):
            kg_display_name = hpo.kg_disease_name(rd["kg_xid"]) or ""

        results.append(DiseaseScore(
            disease_id=disease_id,
            disease_name=d_name,
            query_name=rd["query_name"],
            kg_name=kg_display_name,
            hpo_score=hpo_score_norm,
            kg_score=kg_score_norm,
            hpo_hybrid=hpo_hybrid,
            kg_hybrid=kg_hybrid,
            inclusion=0.0,
            jaccard=0.0,
            matched_symptoms=sorted(list(set(matched_names))),
            contradicted=sorted(list(set(contradicted_names))),
            fol_string=fol,
            askable=askable,
            source=source
        ))

    results.sort(key=lambda x: (x.hpo_score, x.kg_score), reverse=True)
    return results


# ---------------------------------------------------------------------------
# All-disease ranking (for ddx_hpo / ddx_kg commands)
# ---------------------------------------------------------------------------

def rank_all_hpo_diseases(symptoms: SymptomSets) -> list[DiseaseScore]:
    """
    Score every disease in the HPO database against the patient symptom set.

    Uses set operations (O(|profile|) per disease) instead of building a
    dense N x 13000 matrix.  The math is identical to the matrix approach.

    Returns list of DiseaseScore sorted by hpo_score descending.
    """
    from hpo_loader import hpo

    present = symptoms.present
    absent = symptoms.absent
    confirmed = present | absent

    results: list[DiseaseScore] = []
    for disease_id in hpo._disease_to_symptoms:
        d_name = hpo.disease_name(disease_id)
        d_present = hpo.disease_present_ids(disease_id)
        d_absent = hpo.disease_absent_ids(disease_id)

        profile_size = len(d_present) + len(d_absent)
        if profile_size == 0:
            continue

        # --- Matrix score (equivalent to V_p · A_HPO) ---
        match_present = present & d_present                # 1 * 1
        match_absent  = absent & d_absent                  # -1 * -1
        contra_pa     = present & d_absent                 # 1 * -1
        contra_ap     = absent & d_present                 # -1 * 1

        raw = (len(match_present) + len(match_absent)
               - len(contra_pa) - len(contra_ap))
        hpo_score = round(raw / profile_size, 4)

        # --- Hybrid score (present-only Inclusion+Jaccard) ---
        if present and d_present:
            inter = present & d_present
            union = present | d_present
            hpo_hybrid = round(
                0.5 * len(inter) / len(present)
                + 0.5 * len(inter) / len(union), 4
            )
        else:
            hpo_hybrid = 0.0

        # --- Matched / contradicted names ---
        matched_names = [hpo.symptom_name(s) for s in sorted(match_present)]
        contradicted_names = sorted(
            hpo.symptom_name(s)
            for s in (contra_pa | contra_ap)
        )

        fol = compile_fol_string(match_present, match_absent, d_name)
        askable = hpo.askable_symptoms(disease_id, confirmed_hpo_ids=confirmed)

        results.append(DiseaseScore(
            disease_id=disease_id,
            disease_name=d_name,
            query_name=d_name,
            kg_name="",
            hpo_score=hpo_score,
            kg_score=0.0,
            hpo_hybrid=hpo_hybrid,
            kg_hybrid=0.0,
            inclusion=0.0,
            jaccard=0.0,
            matched_symptoms=matched_names,
            contradicted=contradicted_names,
            fol_string=fol,
            askable=askable,
            source="hpo",
        ))

    results.sort(key=lambda x: x.hpo_score, reverse=True)
    return results


def rank_all_kg_diseases(
    symptoms: SymptomSets,
    kg_disease_symptoms: dict[str, set[str]],
) -> list[DiseaseScore]:
    """
    Score every disease in PrimeKG against the patient symptom set.

    Iterates over MONDO-id keys in *kg_disease_symptoms* (raw PrimeKG
    symptom-name strings), bridges them to HPO IDs, and computes the
    KG matrix + hybrid scores.

    Returns list of DiseaseScore sorted by kg_score descending.
    """
    from hpo_loader import hpo

    present = symptoms.present
    absent = symptoms.absent
    confirmed = present | absent

    # Isolate x_id keys (numeric or underscore-delimited IDs) — skip duplicate
    # lowercase disease-name keys.  Logic mirrors _fuzzy_kg_symptom_lookup.
    id_keys = sorted(
        k for k in kg_disease_symptoms
        if k.isdigit() or k.startswith("MONDO:") or "_" in k
    )

    results: list[DiseaseScore] = []
    for x_id in id_keys:
        raw_strings = kg_disease_symptoms[x_id]
        if not raw_strings:
            continue

        # Bridge PrimeKG symptom strings -> HPO IDs
        kg_ids = hpo.kg_symptoms_to_ids(list(raw_strings))
        if not kg_ids:
            continue

        # --- Matrix score (PrimeKG has no -1 entries) ---
        match_present = present & kg_ids      # 1 * 1
        contra_absent = absent & kg_ids       # -1 * 1   (patient denies but KG links it)
        raw = len(match_present) - len(contra_absent)
        kg_score = round(raw / len(kg_ids), 4)

        # --- Hybrid score (present-only Inclusion+Jaccard) ---
        if present:
            inter = present & kg_ids
            union = present | kg_ids
            kg_hybrid = round(
                0.5 * len(inter) / len(present)
                + 0.5 * len(inter) / len(union), 4
            )
        else:
            kg_hybrid = 0.0

        # --- Matched / contradicted names ---
        matched_names = [hpo.symptom_name(s) for s in sorted(match_present)]
        contradicted_names = [hpo.symptom_name(s) for s in sorted(contra_absent)]

        d_name = hpo.kg_disease_name(x_id) or x_id
        fol = compile_fol_string(match_present, set(), d_name)

        # Look up HPO disease ID if available (for askable)
        hpo_disease_id = None
        for hpo_did in hpo._disease_to_symptoms:
            if hpo.disease_name(hpo_did).lower() == d_name.lower():
                hpo_disease_id = hpo_did
                break
        askable = (
            hpo.askable_symptoms(hpo_disease_id, confirmed_hpo_ids=confirmed)
            if hpo_disease_id
            else []
        )

        results.append(DiseaseScore(
            disease_id=x_id,
            disease_name=d_name,
            query_name=d_name,
            kg_name=d_name,
            hpo_score=0.0,
            kg_score=kg_score,
            hpo_hybrid=0.0,
            kg_hybrid=kg_hybrid,
            inclusion=0.0,
            jaccard=0.0,
            matched_symptoms=matched_names,
            contradicted=contradicted_names,
            fol_string=fol,
            askable=askable,
            source="kg",
        ))

    results.sort(key=lambda x: x.kg_score, reverse=True)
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
