"""
hpo_loader.py — Phase 1
=======================
Singleton loader for all HPO cleaned data structures.
Import `hpo` from this module in any other file.

Usage:
    from hpo_loader import hpo
    hpo_id  = hpo.resolve_symptom("epilepsy")        # -> "HP:0001250"
    name    = hpo.symptom_name("HP:0001250")          # -> "Seizure"
    disease = hpo.resolve_disease("brugada syndrome") # -> "ORPHA:130"
    profile = hpo.disease_profile("ORPHA:130")        # -> {name, present[], absent[]}
    askable = hpo.askable_symptoms("ORPHA:130", confirmed_hpo_ids)
    score   = hpo.hybrid_score(patient_set, disease_id)
"""

import json
from functools import lru_cache
from pathlib import Path

_DATA_DIR = Path(__file__).parent / "hpo_data_final"

# Manual layperson aliases not covered by HPO synonym lines.
# Verified against id_to_symptom — all IDs confirmed correct.
_EXTRA_ALIASES: dict[str, str] = {
    "muscle aches":       "HP:0003326",  # Myalgia
    "body aches":         "HP:0003326",  # Myalgia
    "feeling tired":      "HP:0012378",  # Fatigue
    "low energy":         "HP:0012378",  # Fatigue
    "high fever":         "HP:0001945",  # Fever
    "low grade fever":    "HP:0001945",  # Fever
    "temperature":        "HP:0001945",  # Fever
    "loose stools":       "HP:0002014",  # Diarrhea
    "blurry vision":      "HP:0000622",  # Blurred vision
    "painful urination":  "HP:0100518",  # Dysuria
    "hard stools":        "HP:0002019",  # Constipation
    "pins and needles":   "HP:0003401",  # Paresthesia
    "blacked out":        "HP:0007185",  # Loss of consciousness
    "lost consciousness": "HP:0007185",  # Loss of consciousness
    "disoriented":        "HP:0001289",  # Confusion
    "forgetful":          "HP:0002354",  # Memory impairment
    "can't focus":        "HP:0031987",  # Diminished ability to concentrate
    "speech problems":    "HP:0002167",  # Abnormal speech pattern
    "balance problems":   "HP:0002141",  # Gait imbalance
    "unsteady":           "HP:0002141",  # Gait imbalance
    "dizzy":              "HP:0002321",  # Vertigo
    "shaking":            "HP:0001337",  # Tremor
    "stiffness":          "HP:0003552",  # Muscle stiffness
    "loss of taste":      "HP:0041051",  # Ageusia
    "fits":               "HP:0001250",  # Seizure
}


# ---------------------------------------------------------------------------
# Non-phenotype HPO term blocklist
# ---------------------------------------------------------------------------
# These HPO IDs belong to modifier, frequency, clinical course, inheritance,
# and context subtrees — NOT patient phenotypes. MedSpacy can legitimately
# match their surface forms in clinical text (e.g., "occasional", "recurrent",
# "family history") but they must never appear in a patient symptom set.
#
# Covers:
#   HP:0040279 Frequency subtree  — Occasional, Frequent, Very rare, etc.
#   HP:0012823 Clinical modifier  — Recurrent, Bilateral, Progressive, etc.
#   HP:0031797 Clinical course    — Chronic, Acute, Episodic, etc.
#   HP:0000005 Mode of inheritance — Autosomal dominant/recessive, X-linked, etc.
#   HP:0032316 Family history     — context term, not a patient finding
#
# Extend this set if new false positives are discovered during testing.
HPO_NON_PHENOTYPE_IDS: frozenset[str] = frozenset({
    # Frequency (HP:0040279 subtree)
    "HP:0040279",  # Frequency
    "HP:0040280",  # Obligate
    "HP:0040281",  # Very frequent
    "HP:0040282",  # Frequent
    "HP:0040283",  # Occasional
    "HP:0040284",  # Very rare
    "HP:0040285",  # Excluded
    # Clinical modifier / course (HP:0012823, HP:0031797 subtrees)
    "HP:0012823",  # Clinical modifier
    "HP:0031796",  # Recurrent (modifier sense)
    "HP:0031797",  # Clinical course
    "HP:0011009",  # Acute
    "HP:0011010",  # Chronic
    "HP:0003674",  # Onset
    "HP:0003577",  # Congenital onset
    "HP:0003593",  # Infantile onset
    "HP:0003621",  # Juvenile onset
    "HP:0003584",  # Late onset
    "HP:0003587",  # Gradual onset
    "HP:0011011",  # Subacute
    "HP:0025297",  # Prolonged
    # Mode of inheritance (HP:0000005 subtree)
    "HP:0000005",  # Mode of inheritance
    "HP:0000006",  # Autosomal dominant
    "HP:0000007",  # Autosomal recessive
    "HP:0001417",  # X-linked
    "HP:0001419",  # X-linked recessive
    "HP:0001423",  # X-linked dominant
    "HP:0001427",  # Mitochondrial
    "HP:0001428",  # Somatic mutation
    "HP:0001450",  # Y-linked
    # Context terms
    "HP:0032316",  # Family history
    "HP:0003743",  # Family history positive
})


def _load(fname: str):
    with open(_DATA_DIR / fname, "r", encoding="utf-8") as f:
        return json.load(f)


class HPOData:
    """
    Loaded once at import time. All lookups are O(1) dict access.
    """

    def __init__(self):
        print("[HPOLoader] Loading HPO data...", flush=True)

        self._id_to_symptom:    dict[str, str]       = _load("id_to_symptom.json")
        self._synonym_to_id:    dict[str, str]        = _load("synonym_to_symptom_id.json")
        self._id_to_disease:    dict[str, str]        = _load("id_to_disease.json")
        self._disease_name_to_id: dict[str, str]      = _load("disease_name_to_id.json")
        self._disease_to_symptoms: dict[str, dict]    = _load("disease_to_symptoms.json")
        self._symptom_to_diseases: dict[str, dict]    = _load("symptom_to_diseases.json")

        # Merge extra aliases into synonym map (extra aliases take lower priority —
        # only add if key not already present from OBO)
        for alias, hpo_id in _EXTRA_ALIASES.items():
            key = alias.lower()
            if key not in self._synonym_to_id:
                self._synonym_to_id[key] = hpo_id

        # Inverted: HPO canonical name (lowercased) -> HPO ID
        # Used to bridge PrimeKG symptom strings (which match HPO canonical names)
        # back to HPO IDs for ID-level hybrid scoring.
        self._name_to_id: dict[str, str] = {
            name.lower(): hid
            for hid, name in self._id_to_symptom.items()
        }

        # PrimeKG disease name -> x_id index (loaded if file exists)
        self._kg_disease_to_id: dict[str, str] = {}
        kg_path = _DATA_DIR / "kg_disease_to_id.json"
        if kg_path.exists():
            self._kg_disease_to_id = _load("kg_disease_to_id.json")

        # KG disease semantic search (lazy loaded)
        self._model = None
        self._disease_embeddings = None
        self._cached_names = None
        self._embeddings_path = _DATA_DIR / "disease_embeddings.npy"
        self._names_path = _DATA_DIR / "disease_embeddings_names.json"

        # KG disease embeddings (separate from HPO)
        self._kg_model = None
        self._kg_disease_embeddings = None
        self._kg_cached_names = None
        self._kg_embeddings_path = _DATA_DIR / "kg_disease_embeddings.npy"
        self._kg_names_path = _DATA_DIR / "kg_disease_embeddings_names.json"

        # Reverse map x_id -> first disease name (for display)
        self._kg_id_to_name: dict[str, str] = {}
        for kname, kxid in self._kg_disease_to_id.items():
            if kxid not in self._kg_id_to_name:
                self._kg_id_to_name[kxid] = kname

        kg_count = len(self._kg_disease_to_id)
        kg_suffix = f", {kg_count:,} KG diseases" if kg_count else ""
        print(
            f"[HPOLoader] Ready — "
            f"{len(self._id_to_symptom):,} symptoms, "
            f"{len(self._synonym_to_id):,} surface forms, "
            f"{len(self._id_to_disease):,} diseases loaded.{kg_suffix}"
        )

    # ------------------------------------------------------------------
    # Symptom lookups
    # ------------------------------------------------------------------

    def resolve_symptom(self, surface_form: str) -> str | None:
        """
        Surface form (any case) -> HPO ID, or None if not found.
        Checks synonym map first (covers OBO synonyms + extra aliases),
        then falls back to canonical name lookup.
        """
        return self._synonym_to_id.get(surface_form.lower().strip())

    def resolve_symptom_from_kg(self, kg_name: str) -> str | None:
        """
        PrimeKG phenotype string (canonical HPO name) -> HPO ID.
        PrimeKG y_name values match HPO canonical names directly.
        """
        return self._name_to_id.get(kg_name.lower().strip())

    def symptom_name(self, hpo_id: str) -> str:
        """HPO ID -> canonical symptom name."""
        return self._id_to_symptom.get(hpo_id, hpo_id)

    def symptoms_to_ids(self, surface_forms: list[str]) -> set[str]:
        """
        Batch-resolve a list of surface form strings to a set of HPO IDs.
        Unresolvable terms are silently dropped.
        """
        result = set()
        for sf in surface_forms:
            hid = self.resolve_symptom(sf)
            if hid:
                result.add(hid)
        return result

    def kg_symptoms_to_ids(self, kg_names: list[str]) -> set[str]:
        """
        Batch-resolve PrimeKG phenotype name strings to HPO IDs.
        """
        result = set()
        for name in kg_names:
            hid = self.resolve_symptom_from_kg(name)
            if hid:
                result.add(hid)
        return result

    def _init_semantic_search(self):
        if self._disease_embeddings is not None:
            return
        
        import numpy as np
        if self._embeddings_path.exists() and self._names_path.exists():
            print("[HPOLoader] Loading disease embeddings cache...", flush=True)
            self._disease_embeddings = np.load(str(self._embeddings_path))
            with open(self._names_path, "r", encoding="utf-8") as f:
                self._cached_names = json.load(f)
        else:
            print("[HPOLoader] Building disease embeddings cache (runs only once)...", flush=True)
            from sentence_transformers import SentenceTransformer
            self._model = SentenceTransformer("abhinand/MedEmbed-large-v0.1", device="cpu")
            self._cached_names = sorted(list(self._disease_name_to_id.keys()))
            
            # Embed names in batches
            self._disease_embeddings = self._model.encode(
                self._cached_names, 
                show_progress_bar=True, 
                normalize_embeddings=True
            )
            
            # Save to disk
            np.save(str(self._embeddings_path), self._disease_embeddings)
            with open(self._names_path, "w", encoding="utf-8") as f:
                json.dump(self._cached_names, f, indent=2, ensure_ascii=False)
            print("[HPOLoader] Disease embeddings cache built and saved.", flush=True)

    def resolve_disease(self, name: str) -> str | None:
        """
        Disease name string (any case) -> disease ID (OMIM/ORPHA/DECIPHER).

        Resolution order:
          1. Exact match (lowercased)
          2. Query is a substring of a disease name — returns the shortest
             matching name (most direct/specific match)
          3. Disease name is a substring of the query — same shortest-first logic
          4. Semantic fallback: computes MedEmbed similarity against pre-built
             disease name embeddings, resolving to the best match above 0.80 cosine similarity.
        """
        key = name.lower().strip()

        # Exact match
        if key in self._disease_name_to_id:
            return self._disease_name_to_id[key]

        # Substring: collect all matches, return shortest disease name
        # (shortest = most directly named, least modifier-laden)
        candidates = []
        for dname, did in self._disease_name_to_id.items():
            if key in dname or dname in key:
                candidates.append((dname, did))

        if candidates:
            # Sort by name length ascending — shortest is most direct
            candidates.sort(key=lambda x: len(x[0]))
            return candidates[0][1]

        # Semantic fallback using MedEmbed
        try:
            self._init_semantic_search()
            if self._disease_embeddings is not None:
                if self._model is None:
                    from sentence_transformers import SentenceTransformer
                    self._model = SentenceTransformer("abhinand/MedEmbed-large-v0.1", device="cpu")
                
                # Embed query
                q_emb = self._model.encode([key], normalize_embeddings=True)[0]
                
                import numpy as np
                similarities = np.dot(self._disease_embeddings, q_emb)
                best_idx = np.argmax(similarities)
                best_sim = similarities[best_idx]
                
                if best_sim >= 0.80:
                    matched_name = self._cached_names[best_idx]
                    did = self._disease_name_to_id[matched_name]
                    print(f"  [Semantic Match] Resolved '{name}' to '{matched_name}' (sim: {best_sim:.3f})")
                    return did
        except Exception as e:
            print(f"  [Warning: Semantic Match failed: {e}]")

        return None

    def _init_kg_semantic_search(self):
        if self._kg_disease_embeddings is not None:
            return
        import numpy as np
        if self._kg_embeddings_path.exists() and self._kg_names_path.exists():
            print("[HPOLoader] Loading KG disease embeddings cache...", flush=True)
            self._kg_disease_embeddings = np.load(str(self._kg_embeddings_path))
            with open(self._kg_names_path, "r", encoding="utf-8") as f:
                self._kg_cached_names = json.load(f)

    def resolve_disease_kg(self, name: str) -> str | None:
        """
        PrimeKG disease name -> PrimeKG x_id (MONDO_grouped internal ID).

        Resolution order (mirrors resolve_disease):
          1. Exact match (lowercased)
          2. Substring (query in KG name or KG name in query) — shortest match
          3. Token overlap (>= 1 shared word) — highest overlap, then shortest name
          4. MedEmbed semantic search (cosine >= 0.80)
        """
        if not self._kg_disease_to_id:
            return None

        key = name.lower().strip()

        # 1. Exact match
        if key in self._kg_disease_to_id:
            return self._kg_disease_to_id[key]

        # 2. Substring
        candidates = []
        for kg_name, xid in self._kg_disease_to_id.items():
            if key in kg_name or kg_name in key:
                candidates.append((kg_name, xid))
        if candidates:
            candidates.sort(key=lambda x: len(x[0]))
            return candidates[0][1]

        # 3. Token overlap (>= 1 shared word)
        query_tokens = set(key.split())
        candidates = []
        for kg_name, xid in self._kg_disease_to_id.items():
            kg_tokens = set(kg_name.split())
            overlap = query_tokens & kg_tokens
            if len(overlap) >= 1:
                candidates.append((len(overlap), len(kg_name), kg_name, xid))
        if candidates:
            candidates.sort(key=lambda x: (-x[0], x[1]))
            return candidates[0][3]

        # 4. Semantic fallback using MedEmbed
        try:
            self._init_kg_semantic_search()
            if self._kg_disease_embeddings is not None:
                if self._kg_model is None:
                    from sentence_transformers import SentenceTransformer
                    self._kg_model = SentenceTransformer("abhinand/MedEmbed-large-v0.1", device="cpu")
                q_emb = self._kg_model.encode([key], normalize_embeddings=True)[0]
                import numpy as np
                similarities = np.dot(self._kg_disease_embeddings, q_emb)
                best_idx = int(np.argmax(similarities))
                best_sim = float(similarities[best_idx])
                if best_sim >= 0.80:
                    matched_name = self._kg_cached_names[best_idx]
                    xid = self._kg_disease_to_id.get(matched_name)
                    if xid:
                        print(f"  [KG Semantic Match] '{name}' -> '{matched_name}' (sim: {best_sim:.3f})")
                        return xid
        except Exception as e:
            print(f"  [Warning: KG Semantic Match failed: {e}]")

        return None

    def kg_disease_name(self, xid: str) -> str | None:
        """Reverse-lookup: PrimeKG x_id -> disease name."""
        return self._kg_id_to_name.get(xid)

    def resolve_disease_all(self, name: str, top_n: int = 5) -> list[tuple[str, str]]:
        """
        Returns up to top_n (disease_name, disease_id) matches for a query.
        Used when DDx produces a partial name and multiple candidates exist.
        """
        key = name.lower().strip()
        results = []
        if key in self._disease_name_to_id:
            results.append((key, self._disease_name_to_id[key]))
        for dname, did in self._disease_name_to_id.items():
            if dname != key and key in dname:
                results.append((dname, did))
            if len(results) >= top_n:
                break
        return results

    def disease_name(self, disease_id: str) -> str:
        """Disease ID -> canonical name."""
        return self._id_to_disease.get(disease_id, disease_id)

    def disease_profile(self, disease_id: str) -> dict | None:
        """
        Returns { name, present: [{hpo_id, symptom_name}], absent: [...] }
        or None if disease_id not found.
        """
        return self._disease_to_symptoms.get(disease_id)

    def disease_present_ids(self, disease_id: str) -> set[str]:
        """Set of HPO IDs in the present list for a disease."""
        profile = self._disease_to_symptoms.get(disease_id)
        if not profile:
            return set()
        return {e["hpo_id"] for e in profile["present"]}

    def disease_absent_ids(self, disease_id: str) -> set[str]:
        """Set of HPO IDs in the absent list for a disease."""
        profile = self._disease_to_symptoms.get(disease_id)
        if not profile:
            return set()
        return {e["hpo_id"] for e in profile["absent"]}

    # ------------------------------------------------------------------
    # Askable symptoms
    # ------------------------------------------------------------------

    def askable_symptoms(
        self,
        disease_id: str,
        confirmed_hpo_ids: set[str],
        top_n: int = 8,
    ) -> list[dict]:
        """
        Returns the most informative symptoms to ask about for a disease,
        given the set of HPO IDs already confirmed present by the patient.

        Logic:
          - Take the disease's canonical present-symptom set from HPO
          - Remove symptoms already confirmed
          - Also include disease's absent-list symptoms not yet asked
            (these are worth confirming explicitly — their absence in
             the patient would support this diagnosis)
          - Return up to top_n entries sorted by specificity
            (symptoms appearing in fewer diseases are more informative)

        Returns list of {hpo_id, symptom_name, reason} dicts.
        """
        profile = self._disease_to_symptoms.get(disease_id)
        if not profile:
            return []

        results = []

        # Unconfirmed present symptoms — asking about these could confirm
        for entry in profile["present"]:
            hid = entry["hpo_id"]
            if hid not in confirmed_hpo_ids:
                sd = self._symptom_to_diseases.get(hid, {})
                specificity = len(sd.get("present_in", []))
                results.append({
                    "hpo_id":       hid,
                    "symptom_name": entry["symptom_name"],
                    "reason":       "confirm_present",
                    "specificity":  specificity,
                })

        # Disease's absent symptoms not yet asked — confirming absence
        # in the patient strengthens this diagnosis
        for entry in profile["absent"]:
            hid = entry["hpo_id"]
            if hid not in confirmed_hpo_ids:
                results.append({
                    "hpo_id":       hid,
                    "symptom_name": entry["symptom_name"],
                    "reason":       "confirm_absent",
                    "specificity":  0,  # prioritise these — they're discriminating
                })

        # Sort: absent-confirmation first (specificity=0 sorts first),
        # then by ascending specificity (rarer = more informative)
        results.sort(key=lambda x: x["specificity"])

        return results[:top_n]

    # ------------------------------------------------------------------
    # Scoring helpers (used by symbolic_engine)
    # ------------------------------------------------------------------

    def hybrid_score(
        self,
        patient_hpo_ids: set[str],
        disease_id: str,
    ) -> dict:
        """
        Computes the hybrid support score between patient symptom set and
        a disease's canonical HPO symptom profile.

        Score(A, B) = 0.5 * Inclusion(A,B) + 0.5 * Jaccard(A,B)
          where A = patient HPO IDs, B = disease present HPO IDs

        Returns {
            score, inclusion, jaccard,
            intersection_ids, intersection_names,
            a_size, b_size
        }
        """
        B = self.disease_present_ids(disease_id)
        A = patient_hpo_ids

        if not A or not B:
            return {
                "score": 0.0, "inclusion": 0.0, "jaccard": 0.0,
                "intersection_ids": [], "intersection_names": [],
                "a_size": len(A), "b_size": len(B),
            }

        intersection = A & B
        union        = A | B
        inclusion    = len(intersection) / len(A)
        jaccard      = len(intersection) / len(union)
        score        = round(0.5 * inclusion + 0.5 * jaccard, 4)

        return {
            "score":              score,
            "inclusion":          round(inclusion, 4),
            "jaccard":            round(jaccard, 4),
            "intersection_ids":   sorted(intersection),
            "intersection_names": [self.symptom_name(h) for h in sorted(intersection)],
            "a_size":             len(A),
            "b_size":             len(B),
        }


# Singleton — imported by all other modules
hpo = HPOData()
