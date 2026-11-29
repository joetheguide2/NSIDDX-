"""
scanner.py — NSIDDx+ v2.1
===========================
Changes from v2.0:
  - compute_kg_score() now uses the hybrid formula (Inclusion+Jaccard)
    matching HPO hybrid_score, instead of inclusion-only
  - The hpo_kg_score field reflects this hybrid score

v2.0 changes:
  - overlap_score replaced with symbolic_engine.compute_kg_score()
  - patient_symptoms passed as HPO canonical names (from hpo_loader)
  - _build_disease_symptoms_index builds both string and HPO ID indices
  - scan() result dict adds hpo_kg_score field alongside confidence

NOTE: MONDO IDs and PrimeKG logic are unchanged.
"""

import json
import pickle
import re
import textwrap
from collections import defaultdict

import faiss
import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer

from nsiddx.paths import KG_PATH, MAPPINGS_DIR, SHAREABLE_DIR

FAISS_INDEX_PATH = SHAREABLE_DIR / "faiss_index" / "index.faiss"
FAISS_META_PATH  = SHAREABLE_DIR / "faiss_index" / "index.pkl"
RAG_METADATA_PATH= SHAREABLE_DIR / "metadata.pkl"
MAPPING_PATH     = MAPPINGS_DIR / "umls_to_mondo_mapping.json"


class RareDiseaseScanner:
    def __init__(self):
        self._loaded   = False
        self._full_loaded = False

        # Exposed for symbolic_engine.score_ddx_diseases() to consume
        # {disease_name_lower: set of PrimeKG symptom name strings}
        self.disease_symptoms: dict[str, set[str]] = {}

    # ------------------------------------------------------------------
    # Lazy load
    # ------------------------------------------------------------------

    def _load(self, kg_only: bool = False):
        # If full load already done, nothing to do
        if self._full_loaded:
            return
        # If kg-only already done and that's all we need, skip
        if kg_only and self._loaded:
            return

        if not kg_only:
            print("[Scanner] Loading MedEmbed model on CPU...")
            self.model = SentenceTransformer("abhinand/MedEmbed-large-v0.1", device="cpu", local_files_only=True)

            print("[Scanner] Loading FAISS index...")
            self.faiss_index = faiss.read_index(str(FAISS_INDEX_PATH))
            with open(FAISS_META_PATH, "rb") as f:
                self.faiss_meta = pickle.load(f)

            print("[Scanner] Loading RAG metadata...")
            with open(RAG_METADATA_PATH, "rb") as f:
                rag_data = pickle.load(f)
            self.rag_texts    = rag_data["texts"]
            self.rag_metadata = rag_data["metadata"]
            self.disease_to_chunks: dict[str, list[int]] = defaultdict(list)
            for i, meta in enumerate(self.rag_metadata):
                disease = meta.get("disease", "").strip().lower()
                if disease:
                    self.disease_to_chunks[disease].append(i)

            print("[Scanner] Loading UMLS->MONDO mapping...")
            if MAPPING_PATH.exists():
                with open(MAPPING_PATH) as f:
                    self.umls_to_mondo = json.load(f)
            else:
                # UMLS-derived mappings are not redistributed.  See
                # data/mappings/README.md for how to supply a local copy.
                print(
                    "[Scanner] UMLS->MONDO mapping not found; rare candidates "
                    "cannot be bridged to symbolic scores. See "
                    "data/mappings/README.md."
                )
                self.umls_to_mondo = {}
        else:
            print("[Scanner] Loading data/kg.feather (kg-only mode)...")

        self.kg = pd.read_feather(str(KG_PATH))
        self._build_pheno_parent_child()
        self._build_disease_symptoms_index()
        self._build_disease_drugs_index()
        self._loaded = True
        if not kg_only:
            self._full_loaded = True
        print("[Scanner] All data loaded successfully.")

    # ------------------------------------------------------------------
    # Index builders
    # ------------------------------------------------------------------

    def _build_pheno_parent_child(self):
        pp = self.kg[self.kg["relation"] == "phenotype_phenotype"]
        self.pheno_parent_child: dict[str, str] = {}
        for _, row in pp.iterrows():
            child  = str(row["y_name"]).strip().lower()
            parent = str(row["x_name"]).strip().lower()
            self.pheno_parent_child[child] = parent

    def _build_disease_symptoms_index(self):
        """
        Build two parallel indices per MONDO disease:
          self.disease_symptoms  {mondo_id: set of raw PrimeKG string names}
          self.disease_hpo_ids   {mondo_id: set of HPO IDs (bridged)}

        The HPO ID set is used directly in compute_kg_score().
        The raw string set is exposed as self.disease_symptoms so that
        symbolic_engine.score_ddx_diseases() can also consume it via
        the kg_disease_symptoms parameter.

        PrimeKG y_name values match HPO canonical names — the bridge
        is hpo.resolve_symptom_from_kg() which does a lowercase lookup
        against the inverted id_to_symptom map.
        """
        pheno = self.kg[self.kg["relation"] == "disease_phenotype_positive"]

        self.disease_hpo_ids: dict[str, set[str]] = {}

        try:
            from nsiddx.hpo_loader import hpo
            _hpo_available = True
        except ImportError:
            _hpo_available = False

        for mondo_id, group in pheno.groupby("x_id"):
            raw_names = set(str(s).strip() for s in group["y_name"].tolist())
            deduped   = self._dedup_symptoms(raw_names)

            # Store raw names (used by score_ddx_diseases via kg_disease_symptoms)
            self.disease_symptoms[mondo_id] = deduped

            # Also index by lowercase disease name for name-based lookup
            disease_name = str(group["x_name"].iloc[0]).strip().lower()
            self.disease_symptoms[disease_name] = deduped

            # Bridge to HPO IDs
            if _hpo_available:
                self.disease_hpo_ids[mondo_id] = hpo.kg_symptoms_to_ids(list(deduped))

    def _dedup_symptoms(self, symptoms: set[str]) -> set[str]:
        """Remove child symptoms when their parent is also present."""
        lower_map = {s.lower(): s for s in symptoms}
        keep = set()
        for s_lower, s_orig in lower_map.items():
            if s_lower in self.pheno_parent_child:
                parent_lower = self.pheno_parent_child[s_lower]
                if parent_lower in lower_map:
                    continue
            keep.add(s_orig)
        return keep

    def _build_disease_drugs_index(self):
        drug_relations = ["indication", "contraindication", "drug_effect", "off-label use"]
        drug_rows      = self.kg[self.kg["relation"].isin(drug_relations)]
        self._disease_name_to_drugs: dict[str, list[dict]] = defaultdict(list)
        for _, row in drug_rows.iterrows():
            disease_name = str(row["y_name"]).strip().lower()
            drug_name    = str(row["x_name"]).strip()
            relation     = str(row["relation"]).strip()
            self._disease_name_to_drugs[disease_name].append(
                {"drug": drug_name, "relation": relation}
            )

    # ------------------------------------------------------------------
    # Retrieval
    # ------------------------------------------------------------------

    def _get_mondo_id(self, umls_cui: str) -> str | None:
        return self.umls_to_mondo.get(umls_cui)

    def _get_symptoms_for_mondo(self, mondo_id: str) -> set[str]:
        if mondo_id in self.disease_symptoms:
            return self.disease_symptoms[mondo_id]
        if "_" in mondo_id:
            parts = mondo_id.split("_")
            all_s = set()
            for part in parts:
                if part in self.disease_symptoms:
                    all_s.update(self.disease_symptoms[part])
            return all_s
        return set()

    def _get_hpo_ids_for_mondo(self, mondo_id: str) -> set[str]:
        if mondo_id in self.disease_hpo_ids:
            return self.disease_hpo_ids[mondo_id]
        if "_" in mondo_id:
            parts = mondo_id.split("_")
            all_h = set()
            for part in parts:
                if part in self.disease_hpo_ids:
                    all_h.update(self.disease_hpo_ids[part])
            return all_h
        return set()

    def retrieve(self, case_summary: str, top_k: int = 8) -> list[dict]:
        embedding = self.model.encode(
            [case_summary], normalize_embeddings=True
        ).astype("float32")
        distances, indices = self.faiss_index.search(embedding, top_k)

        disease_scores: dict[str, dict] = {}
        for idx, dist in zip(indices[0], distances[0]):
            if idx < 0 or idx >= len(self.rag_metadata):
                continue
            meta    = self.rag_metadata[idx]
            disease = meta.get("disease", "").strip()
            umls    = meta.get("umls", "").strip()
            if not disease:
                continue
            key        = disease.lower()
            similarity = float(1.0 - dist)
            if key not in disease_scores or similarity > disease_scores[key]["score"]:
                disease_scores[key] = {
                    "disease":          disease,
                    "umls":             umls,
                    "score":            similarity,
                    "chunk_indices":    [],
                    "evidence_snippets": [],
                }
            disease_scores[key]["chunk_indices"].append(int(idx))

        for info in disease_scores.values():
            snippets = []
            for ci in info["chunk_indices"][:2]:
                text = self.rag_texts[ci]
                snippets.append(text[:300] + "..." if len(text) > 300 else text)
            info["evidence_snippets"] = snippets

        sorted_list = sorted(
            disease_scores.values(), key=lambda x: x["score"], reverse=True
        )
        return sorted_list[:top_k]

    # ------------------------------------------------------------------
    # Main scan entry point
    # ------------------------------------------------------------------

    def scan(self, case_summary: str, patient_symptoms: list[str]) -> dict:
        """
        patient_symptoms: list of symptom name strings.
          Caller (main.py) passes HPO canonical names when HPO IDs are
          available (hpo.symptom_name(hid) for hid in state.patient_hpo_ids),
          otherwise falls back to raw strings from state.patient_symptoms.

        Scoring:
          hpo_kg_score from symbolic_engine.compute_kg_score()
          (hybrid Inclusion+Jaccard, HPO-ID-level, using PrimeKG name bridge)
        """
        self._load()

        try:
            from nsiddx.hpo_loader import hpo
            from nsiddx.symbolic_engine import compute_kg_score
            # Resolve patient symptom strings to HPO IDs for ID-level scoring
            patient_hpo_ids = hpo.symptoms_to_ids(patient_symptoms)
            _scoring_available = True
        except ImportError:
            patient_hpo_ids    = set()
            _scoring_available = False

        matches = self.retrieve(case_summary)
        results = []

        for match in matches:
            disease_name = match["disease"]
            umls_cui     = match["umls"]
            mondo_id     = self._get_mondo_id(umls_cui)

            # Raw PrimeKG symptom strings for this disease
            disease_symptoms_raw = self._get_symptoms_for_mondo(mondo_id) if mondo_id else set()

            # ── NEW: HPO-ID-level KG score ──────────────────────────────
            if _scoring_available and disease_symptoms_raw and patient_hpo_ids:
                kg_result  = compute_kg_score(patient_hpo_ids, disease_symptoms_raw)
                hpo_kg_score   = kg_result["score"]
                matching_names = kg_result["intersection_names"]
            else:
                # Fallback: original string-level overlap (inclusion from disease side)
                patient_str_set   = {s.lower().strip() for s in patient_symptoms}
                disease_str_lower = {s.lower().strip() for s in disease_symptoms_raw}
                matching_str      = [s for s in disease_symptoms_raw
                                     if s.lower().strip() in patient_str_set]
                hpo_kg_score = (len(matching_str) / len(disease_symptoms_raw)
                                if disease_symptoms_raw else 0.0)
                matching_names = matching_str[:10]

            judgment = {"judgment": "", "reasoning": ""}

            missing = [
                s for s in disease_symptoms_raw
                if s.lower().strip() not in {p.lower() for p in patient_symptoms}
            ]
            drugs = self._get_drugs_for_disease(disease_name)

            results.append({
                "disease_name":             disease_name,
                "umls_cui":                 umls_cui,
                "mondo_id":                 mondo_id or "",
                "confidence":               round(match["score"], 3),
                # v2: HPO-ID-level KG presence score (replaces overlap_score)
                "hpo_kg_score":             round(hpo_kg_score, 3),
                "llm_judgment":             judgment["judgment"],
                "llm_reasoning":            judgment["reasoning"],
                "matching_symptoms":        matching_names[:10],
                "missing_symptoms":         {
                    "askable":          missing[:10],
                    "diagnostic_tests": [],
                },
                "relevant_treatments":      drugs.get("indications", [])[:5],
                "contraindicated_treatments": drugs.get("contraindications", [])[:5],
                "rag_evidence_snippets":    match["evidence_snippets"],
            })

        results.sort(key=lambda x: x["confidence"], reverse=True)

        return {
            "rare_disease_matches": results,
            "scan_summary":         f"Found {len(results)} rare disease candidates.",
        }

    def _get_drugs_for_disease(self, disease_name: str) -> dict:
        drugs            = self._disease_name_to_drugs.get(disease_name.lower(), [])
        indications      = [d["drug"] for d in drugs if d["relation"] == "indication"]
        contraindications= [d["drug"] for d in drugs if d["relation"] == "contraindication"]
        return {"indications": indications, "contraindications": contraindications}


scanner = RareDiseaseScanner()
