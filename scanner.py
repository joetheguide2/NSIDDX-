"""
scanner.py — NSIDDx+ v2.0
===========================
Changes from v1.0:
  - overlap_score replaced with symbolic_engine.compute_kg_score()
    (presence-only HPO-ID-level scoring via PrimeKG name bridge)
  - patient_symptoms passed as HPO canonical names (from hpo_loader)
    so PrimeKG string matching is ID-bridged, not raw string
  - disease_symptoms dedup via hpo.kg_symptoms_to_ids() happens in
    compute_kg_score — scanner itself stays clean
  - _build_disease_symptoms_index now also builds _disease_hpo_ids
    (set[str] of HPO IDs per MONDO ID) for direct set ops
  - scan() result dict adds hpo_kg_score field alongside confidence

NOTE: MONDO IDs and PrimeKG logic are unchanged — this is deliberate.
The FAISS retrieval and UMLS->MONDO bridge are kept as-is.
Only the scoring layer is replaced.
"""

import json
import pickle
import re
import textwrap
from collections import defaultdict
from pathlib import Path

import faiss
import numpy as np
import pandas as pd
from sentence_transformers import SentenceTransformer

HERE             = Path(__file__).parent
FAISS_INDEX_PATH = HERE / "shareable" / "faiss_index" / "index.faiss"
FAISS_META_PATH  = HERE / "shareable" / "faiss_index" / "index.pkl"
RAG_METADATA_PATH= HERE / "shareable" / "metadata.pkl"
MAPPING_PATH     = HERE / "umls_to_mondo_mapping.json"
KG_PATH          = HERE / "kg.feather"


class RareDiseaseScanner:
    def __init__(self, llm=None):
        self.llm      = llm
        self._loaded  = False

        # Exposed for symbolic_engine.score_ddx_diseases() to consume
        # {disease_name_lower: set of PrimeKG symptom name strings}
        self.disease_symptoms: dict[str, set[str]] = {}

    # ------------------------------------------------------------------
    # Lazy load
    # ------------------------------------------------------------------

    def _load(self):
        if self._loaded:
            return

        print("[Scanner] Loading MedEmbed model on CPU...")
        self.model = SentenceTransformer("abhinand/MedEmbed-large-v0.1", device="cpu")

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
        with open(MAPPING_PATH) as f:
            self.umls_to_mondo = json.load(f)

        print("[Scanner] Loading kg.feather...")
        self.kg = pd.read_feather(str(KG_PATH))
        self._build_pheno_parent_child()
        self._build_disease_symptoms_index()
        self._build_disease_drugs_index()
        self._loaded = True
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
            from hpo_loader import hpo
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

        Scoring change from v1.0:
          Old: overlap_score = len(matching) / len(disease_symptoms)
               (inclusion from disease side, string matching)
          New: hpo_kg_score from symbolic_engine.compute_kg_score()
               (presence-only, HPO-ID-level, using PrimeKG name bridge)
        """
        self._load()

        try:
            from hpo_loader import hpo
            from symbolic_engine import compute_kg_score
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

            # ── LLM judge ──────────────────────────────────────────────
            if self.llm:
                judgment = self._llm_judge(
                    case_summary, patient_symptoms,
                    disease_name, disease_symptoms_raw,
                    match["evidence_snippets"],
                )
            else:
                judgment = {
                    "judgment":  "uncertain",
                    "reasoning": "LLM judge not configured",
                }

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

        plausible_count = sum(1 for m in results if m["llm_judgment"] == "plausible")
        uncertain_count = sum(1 for m in results if m["llm_judgment"] == "uncertain")

        if plausible_count > 0:
            scan_summary = (
                f"Rare disease scan identified {plausible_count} "
                f"potential match(es) worth considering"
            )
            if uncertain_count > 0:
                scan_summary += f", plus {uncertain_count} uncertain match(es)"
            scan_summary += "."
        else:
            scan_summary = (
                "Rare disease scan found no strong matches. "
                "No rare disease flags at this time."
            )

        return {
            "rare_disease_matches": results,
            "scan_summary":         scan_summary,
            "plausible_count":      plausible_count,
            "uncertain_count":      uncertain_count,
        }

    # ------------------------------------------------------------------
    # LLM judge (unchanged from v1.0)
    # ------------------------------------------------------------------

    def _llm_judge(
        self, case_summary, patient_symptoms,
        disease_name, disease_symptoms, evidence_snippets,
    ):
        from llm_client import simple_prompt
        symptom_list        = "\n".join(f"- {s}" for s in sorted(disease_symptoms)[:30])
        evidence            = "\n\n".join(
            f"Snippet {i+1}: {s}" for i, s in enumerate(evidence_snippets)
        )
        patient_symptom_list = (
            "\n".join(f"- {s}" for s in patient_symptoms)
            if patient_symptoms else "None provided."
        )
        system_prompt = textwrap.dedent("""\
            You are a clinical reasoning assistant evaluating whether a rare disease
            is a plausible consideration for a doctor to flag. This is NOT a diagnosis.
            Evaluate based on: 1. Symptom overlap 2. Clinical plausibility 3. Pattern match.
            Output ONLY a JSON object with:
            - "judgment": one of "plausible", "implausible", "uncertain"
            - "reasoning": brief 1-2 sentence explanation
            Default to "implausible" unless there is genuine clinical overlap.
        """)
        user_prompt = textwrap.dedent(f"""\
            PATIENT CASE SUMMARY: {case_summary}
            PATIENT SYMPTOMS: {patient_symptom_list}
            RARE DISEASE: {disease_name}
            DISEASE SYMPTOMS: {symptom_list}
            RAG EVIDENCE: {evidence}
            Is this rare disease a plausible consideration for the doctor to flag?
        """)
        try:
            import re as _re
            content = simple_prompt(system_prompt, user_prompt, max_tokens=512)
            content = _re.sub(r"^```json\s*", "", content.strip())
            content = _re.sub(r"\s*```$", "", content)
            result  = json.loads(content)
            return {
                "judgment":  result.get("judgment", "uncertain"),
                "reasoning": result.get("reasoning", ""),
            }
        except Exception as e:
            return {"judgment": "uncertain", "reasoning": f"LLM judge failed: {e}"}

    def _get_drugs_for_disease(self, disease_name: str) -> dict:
        drugs            = self._disease_name_to_drugs.get(disease_name.lower(), [])
        indications      = [d["drug"] for d in drugs if d["relation"] == "indication"]
        contraindications= [d["drug"] for d in drugs if d["relation"] == "contraindication"]
        return {"indications": indications, "contraindications": contraindications}


scanner = RareDiseaseScanner()
