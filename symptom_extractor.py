"""
symptom_extractor.py — Phase 2
================================
Extracts present and absent symptoms from clinical text, resolving
each to an HPO ID via the HPO synonym map.

Returns two separate lists:
    present_symptoms: list[dict]  — [{text, hpo_id, hpo_name}]
    absent_symptoms:  list[dict]  — [{text, hpo_id, hpo_name}]

This split is required by:
  - symbolic_engine.compile_fol_string()  (needs both sets)
  - State.patient_hpo_ids / State.absent_hpo_ids
  - The askable symptoms logic (needs to know what's already confirmed)
"""

import json
from pathlib import Path

HERE = Path(__file__).parent

# symptom_cache.json stores additional layperson surface forms
# discovered during operation. Populated by cache_symptom() below.
SYMPTOM_CACHE_PATH = HERE / "symptom_cache.json"


def _load_cache() -> set[str]:
    if SYMPTOM_CACHE_PATH.exists():
        with open(SYMPTOM_CACHE_PATH) as f:
            return set(json.load(f))
    return set()


def cache_symptom(surface_form: str):
    """
    Persist a new surface form to symptom_cache.json so it's available
    on next load. Call this when the LLM or practitioner introduces a
    new symptom term not yet in the HPO synonym map.
    """
    cache = _load_cache()
    cache.add(surface_form.lower().strip())
    with open(SYMPTOM_CACHE_PATH, "w") as f:
        json.dump(sorted(cache), f, indent=2)


class SymptomExtractor:
    def __init__(self):
        self._loaded    = False
        self.nlp        = None
        self._use_medspacy = False
        # All surface forms known to this extractor (from cache)
        self._cached_terms: set[str] = set()

    def _load(self):
        if self._loaded:
            return

        self._cached_terms = _load_cache()

        try:
            import spacy
            from spacy.language import Language
            from medspacy.ner import TargetMatcher, TargetRule
            from medspacy.context import ConText, ConTextRule
            from hpo_loader import hpo

            # Build target rules from:
            # 1. All HPO synonym surface forms (43,110 terms)
            # 2. Cached terms from symptom_cache.json
            all_surface_forms = set(hpo._synonym_to_id.keys()) | self._cached_terms
            rules = [TargetRule(term, "SYMPTOM") for term in sorted(all_surface_forms)]

            @Language.factory("symp_matcher", default_config={})
            def mk_matcher(nlp, name):
                m = TargetMatcher(nlp)
                m.add(rules)
                return m

            @Language.factory("symp_ctx", default_config={})
            def mk_ctx(nlp, name):
                ctx = ConText(nlp)
                ctx.add([
                    ConTextRule("no",           "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("denies",        "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("denied",        "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("without",       "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("negative for",  "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("absence of",    "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("absent",        "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("does not have", "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("no history of", "NEGATED_EXISTENCE",  direction="forward"),
                    ConTextRule("never had",     "NEGATED_EXISTENCE",  direction="forward"),
                ])
                return ctx

            self.nlp = spacy.load("en_core_web_sm")
            self.nlp.add_pipe("symp_matcher", last=True)
            self.nlp.add_pipe("symp_ctx",     last=True)
            self._use_medspacy = True
            print("[SymptomExtractor] MedSpacy pipeline ready.")

        except Exception as e:
            print(f"[SymptomExtractor] MedSpacy not available: {e}")
            print("[SymptomExtractor] Using keyword fallback.")

        self._loaded = True

    def extract(self, text: str) -> tuple[list[dict], list[dict]]:
        """
        Extract symptoms from clinical text.

        Returns:
            present: list of {text, hpo_id, hpo_name}
            absent:  list of {text, hpo_id, hpo_name}

        Both lists contain only entries that resolved to an HPO ID.
        Unresolvable surface forms are silently dropped — they cannot
        contribute to the hybrid score or FOL string.
        """
        if not text or not text.strip():
            return [], []

        self._load()
        from hpo_loader import hpo

        if self._use_medspacy and self.nlp:
            return self._extract_medspacy(text, hpo)
        else:
            return self._extract_keyword(text, hpo)

    def _extract_medspacy(self, text: str, hpo) -> tuple[list[dict], list[dict]]:
        doc = self.nlp(text)
        present_seen: dict[str, dict] = {}
        absent_seen:  dict[str, dict] = {}

        for ent in doc.ents:
            if ent.label_ != "SYMPTOM":
                continue

            surface = ent.text.lower().strip().rstrip(".,;:!?")
            hpo_id  = hpo.resolve_symptom(surface)
            if not hpo_id:
                continue

            is_negated = getattr(ent._, "is_negated", False)
            entry = {
                "text":     surface,
                "hpo_id":   hpo_id,
                "hpo_name": hpo.symptom_name(hpo_id),
            }

            if is_negated:
                if hpo_id not in absent_seen:
                    absent_seen[hpo_id] = entry
            else:
                if hpo_id not in present_seen:
                    present_seen[hpo_id] = entry

        return list(present_seen.values()), list(absent_seen.values())

    def _extract_keyword(self, text: str, hpo) -> tuple[list[dict], list[dict]]:
        """
        Fallback when MedSpacy is unavailable.
        Simple substring scan with negation prefix check.
        """
        text_lower = text.lower()
        present_seen: dict[str, dict] = {}
        absent_seen:  dict[str, dict] = {}

        negation_prefixes = [
            "no ", "not ", "denies ", "denied ", "without ",
            "negative for ", "absence of ", "absent ", "never had ",
            "no history of ", "does not have ",
        ]

        all_terms = set(hpo._synonym_to_id.keys()) | self._cached_terms

        for term in sorted(all_terms, key=len, reverse=True):
            # longest match first to avoid partial overlaps
            if term not in text_lower:
                continue

            hpo_id = hpo.resolve_symptom(term)
            if not hpo_id:
                continue

            # Check if any negation prefix immediately precedes this term
            idx = text_lower.find(term)
            prefix_window = text_lower[max(0, idx - 20): idx]
            is_negated = any(prefix_window.endswith(p) or
                             prefix_window.endswith(p.rstrip()) 
                             for p in negation_prefixes)

            entry = {
                "text":     term,
                "hpo_id":   hpo_id,
                "hpo_name": hpo.symptom_name(hpo_id),
            }

            if is_negated:
                if hpo_id not in absent_seen:
                    absent_seen[hpo_id] = entry
            else:
                if hpo_id not in present_seen:
                    present_seen[hpo_id] = entry

        return list(present_seen.values()), list(absent_seen.values())


# Singleton
extractor = SymptomExtractor()
