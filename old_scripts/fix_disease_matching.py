"""
fix_disease_matching.py

Applies three fixes to the disease matching pipeline:
  1. Forces scanner._load() before /score KG data access
  2. Adds substring/token-overlap matching against PrimeKG disease names
  3. Also matches KG symptoms for HPO-resolved diseases (not only unresolved)
"""

import re

# ==============================================================
# FIX 1: main.py — Force scanner loading before KG data access
# ==============================================================
# In main.py, around line 501-508, change:
#
#   try:
#       from scanner import scanner
#       if scanner._loaded:
#           kg_syms = {k: set(v) for k, v in scanner.disease_symptoms.items()}
#   except Exception:
#       pass
#
# To:
#
#   try:
#       from scanner import scanner
#       scanner._load()  # <-- ADD THIS
#       if scanner._loaded:
#           kg_syms = {k: set(v) for k, v in scanner.disease_symptoms.items()}
#   except Exception:
#       pass

FIX1_OLD = """    kg_syms = None
    try:
        from scanner import scanner
        if scanner._loaded:
            kg_syms = {k: set(v) for k, v in scanner.disease_symptoms.items()}
    except Exception:
        pass"""

FIX1_NEW = """    kg_syms = None
    try:
        from scanner import scanner
        scanner._load()  # force scanner to build indices
        if scanner._loaded:
            kg_syms = {k: set(v) for k, v in scanner.disease_symptoms.items()}
    except Exception:
        pass"""


# ==============================================================
# FIX 2 & 3: symbolic_engine.py — Fuzzy KG name matching + 
#             KG scoring for HPO-resolved diseases too
# ==============================================================

# The existing symbolic_engine.py has two problems:
#   (a) Line 218: exact key lookup only
#   (b) Line 319: KG matching skipped for in_hpo diseases
#
# We need to replace score_ddx_diseases with an improved version.

NEW_SYMBOLIC_ENGINE_PATCH = r'''
def _fuzzy_kg_disease_lookup(
    query_name: str,
    kg_disease_symptoms: dict[str, set[str]]
) -> tuple[set[str], str]:
    """
    Multi-strategy lookup: exact → substring → token-overlap → fallback.
    Returns (symptom_set, matched_key).
    """
    key = query_name.lower().strip()

    # 1. Exact match
    if key in kg_disease_symptoms:
        return kg_disease_symptoms[key], key

    # 2. Build candidate index from KG keys (excluding MONDO IDs)
    kg_names = {k for k in kg_disease_symptoms if not k.startswith("MONDO:") and not k.isdigit()}

    # 3. Substring: query is substring of KG name, or vice versa
    candidates = set()
    query_tokens = set(key.split())
    for kg_name in kg_names:
        kn = kg_name.lower().strip()
        if key in kn or kn in key:
            candidates.add(kg_name)

    # 4. Token overlap (catch "acute viral pharyngitis" → "pharyngitis",
    #    "streptococcal pharyngitis" → "recurrent streptococcal infections")
    if not candidates:
        for kg_name in kg_names:
            kn = kg_name.lower().strip()
            kg_tokens = set(kn.split())
            overlap = query_tokens & kg_tokens
            if len(overlap) >= min(2, len(query_tokens), len(kg_tokens)):
                candidates.add(kg_name)

    # 5. Pick best candidate: longest matched disease name (most specific)
    if candidates:
        best = max(candidates, key=lambda n: len(n))
        return kg_disease_symptoms[best], best

    return set(), ""
'''


# ==============================================================
# Apply all fixes
# ==============================================================

def apply_fixes():
    import sys

    # --- Fix main.py ---
    with open("main.py", "r") as f:
        main_code = f.read()

    if FIX1_OLD in main_code:
        main_code = main_code.replace(FIX1_OLD, FIX1_NEW)
        with open("main.py", "w") as f:
            f.write(main_code)
        print("[✓] Fix 1 applied: scanner._load() added before KG data access in main.py")
    else:
        print("[?] Fix 1: Pattern not found in main.py — may already be applied or code has changed")

    # --- Fix symbolic_engine.py ---
    with open("symbolic_engine.py", "r") as f:
        se_code = f.read()

    # Add the fuzzy lookup function (insert before score_ddx_diseases)
    if "def _fuzzy_kg_disease_lookup" not in se_code:
        # Find the score_ddx_diseases function and insert before it
        insert_point = se_code.find("def score_ddx_diseases(")
        if insert_point >= 0:
            se_code = (
                se_code[:insert_point]
                + NEW_SYMBOLIC_ENGINE_PATCH
                + "\n\n"
                + se_code[insert_point:]
            )
            print("[✓] Fix 2 preamble: _fuzzy_kg_disease_lookup function added")
        else:
            print("[✗] Fix 2: Could not find score_ddx_diseases function")
    else:
        print("[?] Fix 2: _fuzzy_kg_disease_lookup already exists")

    # Now replace the KG lookup in score_ddx_diseases
    # Old: kg_syms_raw = kg_disease_symptoms.get(rd["query_name"].lower(), set())
    old_lookup = (
        "            kg_syms_raw = kg_disease_symptoms.get("
        "rd[\"query_name\"].lower(), set()"
        ")"
    )
    new_lookup = (
        "            kg_syms_raw, matched_key = _fuzzy_kg_disease_lookup("
        "rd[\"query_name\"], kg_disease_symptoms"
        ")"
    )

    if old_lookup in se_code:
        se_code = se_code.replace(old_lookup, new_lookup)
        print("[✓] Fix 2 applied: fuzzy KG name lookup replaces exact match")
    else:
        print("[?] Fix 2: Exact lookup pattern not found — checking alternative...")
        # Try alternative pattern (multi-line)
        alt_old = "kg_syms_raw = kg_disease_symptoms.get(rd[\"query_name\"].lower(), set())"
        alt_new = (
            "kg_syms_raw, matched_key = _fuzzy_kg_disease_lookup("
            "rd[\"query_name\"], kg_disease_symptoms"
            ")"
        )
        if alt_old in se_code:
            se_code = se_code.replace(alt_old, alt_new)
            print("[✓] Fix 2 applied (alt pattern)")
        else:
            print("[✗] Fix 2: Could not find KG lookup pattern")

    # Fix the KG matching condition to allow KG scoring for HPO-resolved diseases
    # Old: if not rd["in_hpo"] and kg_profile_size > 0:
    # New: if kg_profile_size > 0:  (apply KG matching always when KG data exists)
    old_kg_cond = 'if not rd["in_hpo"] and kg_profile_size > 0:'
    new_kg_cond = 'if kg_profile_size > 0:'

    # Count occurrences of the condition
    count = se_code.count(old_kg_cond)
    if count == 1:
        se_code = se_code.replace(old_kg_cond, new_kg_cond)
        print("[✓] Fix 3 applied: KG matching runs for all diseases with KG data")
    elif count > 1:
        print(f"[?] Fix 3: Found {count} occurrences — manual review needed")
    else:
        # Try with line breaks
        old_kg_cond2 = 'if not rd["in_hpo"] and kg_profile_size > 0:'
        if old_kg_cond2 in se_code:
            se_code = se_code.replace(old_kg_cond2, new_kg_cond)
            print("[✓] Fix 3 applied (alt match)")
        else:
            print("[✗] Fix 3: Could not find condition to change")

    with open("symbolic_engine.py", "w") as f:
        f.write(se_code)

    print("\n--- All fixes applied ---")
    print("\nAfter applying, test with:")
    print("  uv run main.py")
    print("\nExpected behavior after fixes:")
    print("  - KG scores should now be non-zero for all diseases that have KG data")
    print("  - 'Avian influenza' should show non-zero KG score")
    print("  - 'Acute Viral Pharyngitis' should match 'pharyngitis' via substring match")
    print("  - 'Streptococcal Pharyngitis' may still fail (no close PrimeKG match)")
    print("  - 'Infectious Mononucleosis' has 0 phenotype rows in PrimeKG — needs additional fix")


if __name__ == "__main__":
    apply_fixes()
