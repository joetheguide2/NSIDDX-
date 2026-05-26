import json
from pathlib import Path

HERE = Path(__file__).parent
SYMPTOM_CACHE = HERE / "symptom_cache.json"
DISEASE_CACHE = HERE / "disease_cache.json"

COMMON_ALIASES = [
    "shortness of breath", "trouble breathing", "difficulty breathing",
    "runny nose", "stuffy nose", "sore throat",
    "muscle aches", "body aches",
    "loss of appetite", "feeling tired", "low energy",
    "high fever", "low grade fever", "temperature",
    "throwing up", "upset stomach",
    "diarrhea", "loose stools",
    "back pain", "joint pain", "stomach pain",
    "heart racing", "racing heart", "palpitations",
    "blurry vision", "blurred vision",
    "ringing in ears", "hot flashes", "night sweats",
    "weight loss", "weight gain", "hair loss",
    "skin rash", "easy bruising",
    "difficulty swallowing", "hoarse voice",
    "blood in stool", "blood in urine",
    "frequent urination", "painful urination",
    "constipation", "hard stools",
    "numbness", "pins and needles", "tingling",
    "passing out", "blacked out", "lost consciousness",
    "confusion", "disoriented",
    "memory problems", "forgetful",
    "concentration problems", "can't focus",
    "speech problems", "slurred speech",
    "balance problems", "unsteady", "dizzy",
    "tremor", "shaking", "stiffness", "weakness",
    "loss of smell", "loss of taste",
]


class SymptomExtractor:
    def __init__(self):
        self._loaded = False
        self.nlp = None
        self._use_medspacy = False

    def _load(self):
        if self._loaded:
            return

        all_terms = set()

        if SYMPTOM_CACHE.exists():
            with open(SYMPTOM_CACHE) as f:
                all_terms.update(json.load(f))

        for alias in COMMON_ALIASES:
            all_terms.add(alias.lower())

        self._all_terms = sorted(all_terms)

        try:
            import spacy
            from spacy.language import Language
            from medspacy.ner import TargetMatcher, TargetRule
            from medspacy.context import ConText, ConTextRule

            rules = [TargetRule(term, "SYMPTOM") for term in self._all_terms]

            @Language.factory("symp_matcher")
            def mk_matcher(nlp, name):
                m = TargetMatcher(nlp); m.add(rules); return m

            @Language.factory("symp_ctx")
            def mk_ctx(nlp, name):
                ctx = ConText(nlp)
                ctx.add([
                    ConTextRule("no", "NEGATED_EXISTENCE"),
                    ConTextRule("denies", "NEGATED_EXISTENCE"),
                    ConTextRule("denied", "NEGATED_EXISTENCE"),
                    ConTextRule("without", "NEGATED_EXISTENCE"),
                    ConTextRule("negative for", "NEGATED_EXISTENCE"),
                ])
                return ctx

            self.nlp = spacy.load("en_core_web_sm")
            self.nlp.add_pipe("symp_matcher")
            self.nlp.add_pipe("symp_ctx")
            self._use_medspacy = True
        except Exception as e:
            print(f"[SymptomExtractor] MedSpacy not available: {e}")
            print("[SymptomExtractor] Using simple keyword matching")

        self._loaded = True

    def extract(self, text: str) -> list[str]:
        if not text or not text.strip():
            return []
        self._load()

        if self._use_medspacy and self.nlp:
            doc = self.nlp(text)
            found = set()
            for ent in doc.ents:
                if ent.label_ == "SYMPTOM":
                    is_neg = getattr(ent._, "is_negated", False)
                    if not is_neg:
                        found.add(ent.text.lower().strip().rstrip(".,;:!?"))
            return sorted(found)

        text_lower = text.lower()
        found = set()
        for term in self._all_terms:
            if term in text_lower:
                if f"no {term}" not in text_lower and f"denies {term}" not in text_lower:
                    found.add(term)
        return sorted(found)


extractor = SymptomExtractor()
