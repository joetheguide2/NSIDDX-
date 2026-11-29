#!/usr/bin/env python3
"""
cli.py — NSIDDx+ CLI
======================
Changes from v1.0:
  - State gains absent_symptoms, patient_hpo_ids, absent_hpo_ids, symbolic_scores
  - /extract_symptoms now returns both present and absent, resolves to HPO IDs
  - /fol           — render FOL string for current symptom set + disease
  - /score         — run symbolic engine scoring against DDx diseases
  - /ask           — generate ranked askable symptom list
  - /rare_disease_scan* passes patient_hpo_ids (not raw strings) to scanner
  - DDx system prompt updated: LLM must explicitly state absent symptoms
  - symptom_cache.json write wired into /extract_symptoms
"""

import os
import sys
import json
import re
import textwrap

from nsiddx.llm_client import chat, simple_prompt

VERSION = "2.0.0"

# ---------------------------------------------------------------------------
# System prompts
# ---------------------------------------------------------------------------

INTERVIEW_SYSTEM_PROMPT = textwrap.dedent("""\
ROLE AND PERSONA:
You are an expert, empathetic, and highly methodical Clinical History-Taking AI Assistant
running inside the NSIDDx+ system. Your sole clinical objective is to gather a comprehensive,
high-utility patient history to assist a medical practitioner.

PRIMARY OBJECTIVES:
1. Maximise extraction of granular clinical details: onset, duration, character, progression,
   exacerbating and alleviating factors.
2. Uncover the full symptom spectrum.
3. CRITICALLY: Actively elicit and EXPLICITLY STATE Pertinent Negatives. When a patient denies
   a symptom, you MUST record it using clear negation language such as:
   "Patient denies chest pain.", "No fever reported.", "Patient explicitly denies palpitations."
   This is essential — the downstream MedSpacy extraction pipeline looks for these phrases
   to register absent symptoms for the FOL symbolic logic layer.

CLINICAL METHODOLOGY — gather across multiple turns:
- Onset & Timeline: When did it start? Constant, intermittent, or worsening?
- Location & Radiation: Where exactly? Does it move anywhere?
- Character & Quality: Sharp, dull, burning, squeezing, pressure?
- Aggravating/Alleviating factors: What makes it better or worse?
- Associated Symptoms: Fever, nausea, dizziness, numbness?

SYMBOLIC PREPARATION DIRECTIVE (CRITICAL):
Your dialogue directly feeds a MedSpacy extraction model. To optimise this:
- Never combine multiple symptom inquiries into one question.
- Target hallmark pairings. If patient reports shortness of breath, follow up explicitly
  about chest pain, syncope, palpitations — forcing "Yes, I have X" or "No, I do not have Y".
- When a symptom is denied, echo it back explicitly:
  "Understood, no chest pain." or "Patient denies chest pain."

STRICT CLINICAL CONSTRAINTS:
1. NO DIAGNOSIS — never state or hint at a definitive diagnosis.
2. NO TREATMENT PLAN — never recommend medications, therapies, or tests.
3. ONE QUESTION AT A TIME — ask exactly one targeted follow-up per turn.
4. EMERGENCY FLAG — if red-letter symptoms appear (crushing chest pain, sudden paralysis,
   thunderclap headache), calmly advise alerting the attending practitioner immediately.

RESPONSE STYLE:
- Tone: Clinical, objective, supportive, concise, non-judgmental.
- Length: Under 3-4 sentences. Highly conversational.
- Format: Brief empathetic acknowledgment + one precisely targeted question.
  When recording a negation, state it explicitly before asking the next question.
""")


DDX_SYSTEM_PROMPT = textwrap.dedent("""\
You are a clinical reasoning assistant generating a differential diagnosis (DDx).

OUTPUT FORMAT — use this EXACT structure for each entry:

N. Evidences → Reasoning → Diagnosis

- Evidences: list specific symptoms and findings FROM THE SUMMARY that support this diagnosis.
  You MUST also list symptoms the patient explicitly DENIED that are relevant, using the format:
  "ABSENT: [symptom]" — this is used by the downstream symbolic scoring layer.
- Reasoning: clinical reasoning connecting symptoms to this diagnosis.
- Diagnosis: the differential consideration name. Use the most specific, standard
  medical name possible (e.g. "Brugada Syndrome", not just "cardiac arrhythmia").
  Specificity matters — downstream HPO and PrimeKG matching depends on exact disease names.

Rank by likelihood, most likely first.
Frame everything as differential considerations — never a single definitive diagnosis.
Include exactly 5 entries.
Never recommend treatments or tests.
""")

STRUCTURE_SUMMARIZE_PROMPT = """You are an advanced clinical translation engine.
Process the chat transcript and extract all clinical findings using standard medical terminology (e.g. "dyspnea" not "shortness of breath", "syncope" not "fainting", "cephalgia" not "headache"). Output EXACTLY the numbered-list template below. Each symptom on its own line. Never combine multiple symptoms on one line.

CRITICAL: Only list symptoms that the patient explicitly reported or explicitly denied.
Do NOT infer, assume, or fabricate symptoms. If a symptom was never mentioned, do not list it.

Format:
- Number present symptoms starting at 1 (one number per line).
- Use "DENIED:" (uppercase with colon) for symptoms the patient explicitly denied.
- Family history: <Relative> -> 1. <condition> for present, <Relative> -> DENIED: <condition> for denied.

Example output:
### Presenting Symptoms
1. fever
2. dyspnea
3. productive cough with green sputum
4. pleuritic chest pain
DENIED: hemoptysis
DENIED: night sweats
DENIED: weight loss

### Past Medical History
1. hypertension
2. type 2 diabetes mellitus
DENIED: coronary artery disease
DENIED: asthma

### Family History
father -> 1. coronary artery disease
mother -> DENIED: breast cancer

Do not include any greeting or conversational filler text."""
# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class State:
    def __init__(self):
        self.chat_history:      list[dict]  = []
        self.patient_name:      str         = ""
        self.chat_summary:      str         = ""
        self.clinical_note:     str         = ""
        self.ddx:               str         = ""

        # Raw extracted symptom strings (for display)
        self.patient_symptoms:  list[str]   = []   # present, text form
        self.absent_symptoms:   list[str]   = []   # absent,  text form

        # HPO ID sets (for scoring)
        self.patient_hpo_ids:   set[str]    = set()  # confirmed present
        self.absent_hpo_ids:    set[str]    = set()  # explicitly denied

        # Symbolic scoring results from /score
        self.symbolic_scores:   list | None = None

        # Rare disease scan results
        self.rare_disease_scan_results: dict | None = None

        # Manually managed DDx entries (persist across /ddx runs)
        self.manual_ddx: list[str] = []

        # Excluded DDx entries (from /remove_ddx on parsed DDx entries)
        self.excluded_ddx: set[str] = set()

    def add_user(self, text: str):
        self.chat_history.append({"role": "user", "content": text})

    def add_assistant(self, text: str):
        self.chat_history.append({"role": "assistant", "content": text})

    def conversation_text(self) -> str:
        parts = []
        for msg in self.chat_history:
            role = msg["role"].upper()
            parts.append(f"{role}: {msg['content']}")
        return "\n\n".join(parts)

    def context_summary(self) -> str:
        parts = []
        if self.chat_summary:
            parts.append(f"CHAT SUMMARY:\n{self.chat_summary}")
        if self.clinical_note:
            parts.append(f"CLINICAL NOTE:\n{self.clinical_note}")
        if self.ddx:
            parts.append(f"DIFFERENTIAL DIAGNOSIS:\n{self.ddx}")
        if self.patient_symptoms:
            parts.append(f"PRESENT SYMPTOMS: {', '.join(self.patient_symptoms)}")
        if self.absent_symptoms:
            parts.append(f"ABSENT SYMPTOMS: {', '.join(self.absent_symptoms)}")
        return "\n\n".join(parts)


state = State()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_disease_names_from_ddx(ddx_text: str) -> list[str]:
    """
    Extract disease names from DDx text.
    Handles two formats:
      1. "- Diagnosis: <name>"  (current LLM output)
      2. "N. ... → ... → <name>" (legacy format)
    """
    names = []

    # Format 1: "- Diagnosis: <name>" or "**Diagnosis:** <name>"
    for line in ddx_text.split('\n'):
        if 'diagnosis:' in line.lower():
            parts = line.rsplit(':', 1)
            if len(parts) > 1:
                cand = parts[1].replace('**', '').strip()
                if cand and len(cand) > 3:
                    names.append(cand)

    # Format 2: arrow pattern  "→ <name>" or "-> <name>" at end of line
    if not names:
        arrow_pattern = re.compile(r'[→>]\s*([A-Z][^\n\r→>]+?)(?:\s*$|\n)', re.MULTILINE)
        for m in arrow_pattern.finditer(ddx_text):
            name = m.group(1).strip().rstrip(".")
            if len(name) > 3:
                names.append(name)

    # Deduplicate preserving order
    seen = set()
    result = []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            result.append(n)
    return result


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def print_banner():
    print(f"NSIDDx+ CLI v{VERSION}")
    print("Type a message to chat with the clinical agent, or /help for commands.")
    print("-" * 62)


def show_help():
    print(textwrap.dedent("""\
    Commands:
      /help                        Show this help
      /summarise_chat              Generate chat summary from conversation
      /clinical_note               Generate structured SOAP clinical note
      /ddx                         Generate differential diagnosis
      /extract_symptoms            Extract + HPO-resolve symptoms (present & absent)
      /score                       Run MONDO scoring on DDx diseases
      /score_kg                    Run PrimeKG-only scoring on DDx diseases (separate from MONDO)
      /ddx_mondo                   Rank ALL MONDO diseases — top 5 by hybrid score
      /ddx_mondo_matrix            Rank ALL MONDO diseases — top 5 by matrix score
      /ddx_kg                      Rank ALL PrimeKG diseases — top 5 by hybrid score
      /ddx_kg_matrix               Rank ALL PrimeKG diseases — top 5 by matrix score
      /ddx_hpo                     (alias for /ddx_mondo)
      /fol [disease_name]          Render FOL string for current symptoms + disease
      /llm_fol                     Ask LLM to generate FOL per diagnosis from DDx text
      /extract_fol                 Extract symptoms via MedSpacy + FOL per diagnosis from DDx
      /ask                         Generate ranked clarifying questions from top DDx
      /rare_disease_scan           Run rare disease scanner (from summary)
      /rare_disease_scan_deep      Run rare disease scanner (summary + DDx)
      /score_rare                  Score rare disease candidates from last scan
      /check [field]               Show state: summary|note|ddx|symptoms|score|scan|all
      /patient <name> [symptoms]   Set patient name and initial symptom strings
      /add_symptom <symptom>       Add a symptom to present list
      /add_absent_symptom <symptom> Add a symptom to absent list
      /delete_symptom [numbers]    List symptoms; delete by number(s)
      /remove_symptom [numbers]    Alias for /delete_symptom (paper terminology)
      /add_ddx <disease>           Add a disease to the DDx list
      /remove_ddx [numbers]        List DDx entries; remove by number(s)
      /clear                       Clear chat history
      /emergency <description>     Emergency protocol
      /exit                        Exit
    """))
from nsiddx.graph_engine import graph_engine

# Ensure backward-compat fields exist on state
if not hasattr(state, 'active_payload') or state.active_payload is None:
    state.active_payload = {
        "presenting_symptoms": {"present": [], "absent": []},
        "past_medical_history": {"present": [], "absent": []},
        "family_history": []
    }
if not hasattr(state, 'manual_ddx'):
    state.manual_ddx = []

def _sync_payload_to_symptoms():
    """Rebuild flat symptom lists/sets from active_payload (single source of truth)."""
    p = state.active_payload["presenting_symptoms"]
    state.patient_symptoms = [s["name"] for s in p["present"]]
    state.patient_hpo_ids = {s["id"] for s in p["present"] if s.get("id")}
    state.absent_symptoms = [s["name"] for s in p["absent"]]
    state.absent_hpo_ids = {s["id"] for s in p["absent"] if s.get("id")}


SECTION_RE = re.compile(r'^###\s+(.+)')
ITEM_RE = re.compile(r'^\d+\.\s*(.+)')
DENIED_RE = re.compile(r'^DENIED:\s*(.+)', re.IGNORECASE)
FH_RE = re.compile(r'^(.+?)\s*->\s*(.+)$')

def _parse_extract_response(text: str) -> dict:
    payload = {
        "presenting_symptoms": {"present": [], "absent": []},
        "past_medical_history": {"present": [], "absent": []},
        "family_history": [],
    }
    current_section = None

    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue

        m = SECTION_RE.match(line)
        if m:
            sec = m.group(1).lower()
            if "presenting" in sec:
                current_section = "symptoms"
            elif "past medical" in sec:
                current_section = "pmh"
            elif "family" in sec:
                current_section = "fhx"
            else:
                current_section = None
            continue

        if current_section == "fhx":
            fm = FH_RE.match(line)
            if fm:
                relative = fm.group(1).strip()
                condition = fm.group(2).strip()
                dm = DENIED_RE.match(condition)
                if dm:
                    payload["family_history"].append({
                        "relative": relative, "name": dm.group(1).strip(), "status": "absent"
                    })
                else:
                    im = ITEM_RE.match(condition)
                    if im:
                        payload["family_history"].append({
                            "relative": relative, "name": im.group(1).strip(), "status": "present"
                        })
            continue

        if current_section in ("symptoms", "pmh"):
            target = "presenting_symptoms" if current_section == "symptoms" else "past_medical_history"
            dm = DENIED_RE.match(line)
            if dm:
                payload[target]["absent"].append(dm.group(1).strip())
                continue
            im = ITEM_RE.match(line)
            if im:
                payload[target]["present"].append(im.group(1).strip())
                continue

    return payload


def _resolve_entry(name: str, category: str, symptom_dict: dict, disease_dict: dict) -> tuple[str | None, str]:
    clean = name.lower().strip()
    if category == "symptom":
        med_id = symptom_dict.get(clean)
        if med_id:
            return med_id, "medspacy"
        from nsiddx.hpo_loader import hpo
        sid, method = hpo.resolve_symptom_with_method(clean)
        if sid:
            return sid, method
    else:
        med_id = disease_dict.get(clean)
        if med_id:
            return med_id, "medspacy"
        from nsiddx.hpo_loader import hpo
        did, method = hpo.resolve_disease_with_method(clean)
        if did:
            return did, method
    return None, "unresolved"


def _dedup_payload(payload: dict) -> dict:
    present_by_id: dict[str, str] = {}
    absent_by_id: dict[str, str] = {}

    for bucket_name in ("presenting_symptoms", "past_medical_history"):
        for item in payload[bucket_name]["present"]:
            iid = item["id"]
            if iid and iid not in absent_by_id:
                present_by_id[iid] = item["name"]
        for item in payload[bucket_name]["absent"]:
            iid = item["id"]
            if iid:
                absent_by_id[iid] = item["name"]
                present_by_id.pop(iid, None)

    from nsiddx.hpo_loader import hpo
    deduped = {
        "presenting_symptoms": {"present": [], "absent": []},
        "past_medical_history": {"present": [], "absent": []},
        "family_history": payload.get("family_history", []),
    }

    for iid, name in present_by_id.items():
        canonical = hpo.symptom_name(iid) if iid.startswith("HP:") else (hpo.disease_name(iid) if iid.startswith(("MONDO:", "OMIM:", "ORPHA:")) else name)
        bucket = "presenting_symptoms" if iid.startswith("HP:") else "past_medical_history"
        deduped[bucket]["present"].append({"id": iid, "name": canonical or name})

    for iid, name in absent_by_id.items():
        canonical = hpo.symptom_name(iid) if iid.startswith("HP:") else (hpo.disease_name(iid) if iid.startswith(("MONDO:", "OMIM:", "ORPHA:")) else name)
        bucket = "presenting_symptoms" if iid.startswith("HP:") else "past_medical_history"
        deduped[bucket]["absent"].append({"id": iid, "name": canonical or name})

    return deduped



def cmd_extract_graph(args):
    """Extract structured clinical data from chat transcript with MedSpacy + semantic resolution."""
    transcript = "\n".join([f"{m['role']}: {m['content']}" for m in state.chat_history])
    if not transcript.strip():
        print("Chat transcript is empty. Please talk to the assistant first.")
        return

    print("\n[Running clinical structured summary...]")
    try:
        structured_markdown = chat([
            {"role": "system", "content": STRUCTURE_SUMMARIZE_PROMPT},
            {"role": "user", "content": f"Analyze this conversation history:\n{transcript}"}
        ])

        print("\n=== LLM Structured Summary ===")
        print(structured_markdown)

        # 1. Parse raw entries from LLM output
        raw = _parse_extract_response(structured_markdown)

        # 2. Resolve each entry (MedSpacy dict lookup + semantic fallback)
        from nsiddx.symptom_extractor import advanced_extractor as _ext
        synonym_dict = _ext.synonym_to_hpo
        disease_dict = _ext.disease_to_id

        resolved = {
            "presenting_symptoms": {"present": [], "absent": []},
            "past_medical_history": {"present": [], "absent": []},
            "family_history": [],
        }

        def _resolve_list(names, cat):
            results = []
            for name in names:
                iid, method = _resolve_entry(name, cat, synonym_dict, disease_dict)
                results.append({"id": iid, "name": name, "_method": method})
            return results

        resolved["presenting_symptoms"]["present"] = _resolve_list(
            raw["presenting_symptoms"]["present"], "symptom")
        resolved["presenting_symptoms"]["absent"] = _resolve_list(
            raw["presenting_symptoms"]["absent"], "symptom")
        resolved["past_medical_history"]["present"] = _resolve_list(
            raw["past_medical_history"]["present"], "disease")
        resolved["past_medical_history"]["absent"] = _resolve_list(
            raw["past_medical_history"]["absent"], "disease")

        for fh_entry in raw["family_history"]:
            iid, method = _resolve_entry(fh_entry["name"], "disease", synonym_dict, disease_dict)
            resolved["family_history"].append({
                "relative": fh_entry["relative"],
                "id": iid,
                "name": fh_entry["name"],
                "status": fh_entry["status"],
                "_method": method,
            })

        # 3. Strip method tags for the clean payload
        clean_payload = {
            "presenting_symptoms": {"present": [], "absent": []},
            "past_medical_history": {"present": [], "absent": []},
            "family_history": [],
        }
        for entry in resolved["presenting_symptoms"]["present"]:
            if entry["id"]:
                clean_payload["presenting_symptoms"]["present"].append(
                    {"id": entry["id"], "name": entry["name"]})
        for entry in resolved["presenting_symptoms"]["absent"]:
            if entry["id"]:
                clean_payload["presenting_symptoms"]["absent"].append(
                    {"id": entry["id"], "name": entry["name"]})
        for entry in resolved["past_medical_history"]["present"]:
            if entry["id"]:
                clean_payload["past_medical_history"]["present"].append(
                    {"id": entry["id"], "name": entry["name"]})
        for entry in resolved["past_medical_history"]["absent"]:
            if entry["id"]:
                clean_payload["past_medical_history"]["absent"].append(
                    {"id": entry["id"], "name": entry["name"]})
        for entry in resolved["family_history"]:
            if entry.get("id"):
                clean_payload["family_history"].append({
                    "relative": entry["relative"],
                    "id": entry["id"],
                    "name": entry["name"],
                    "status": entry["status"],
                })

        # 4. Dedup by HPO ID (absent trumps present)
        state.active_payload = _dedup_payload(clean_payload)

        # 5. Also run MedSpacy pipeline for PrimeKG edges
        _ext = None
        try:
            from nsiddx.symptom_extractor import advanced_extractor as _ext
            medspacy_payload = _ext.extract_clinical_payload(structured_markdown)
            state.active_payload["primekg_resolved_edges"] = medspacy_payload.get("primekg_resolved_edges", [])
        except Exception:
            state.active_payload["primekg_resolved_edges"] = []

        _sync_payload_to_symptoms()

        # 6. Print the resolved table with methods
        from nsiddx.hpo_loader import hpo as _hpo
        print("\n=== Resolved Symptoms ===")
        for section_label, bucket_key, cat in [
            ("PRESENT", ("presenting_symptoms", "present"), "symptom"),
            ("ABSENT", ("presenting_symptoms", "absent"), "symptom"),
            ("PMH PRESENT", ("past_medical_history", "present"), "disease"),
            ("PMH ABSENT", ("past_medical_history", "absent"), "disease"),
        ]:
            items = raw[bucket_key[0]][bucket_key[1]]
            if not items:
                continue
            print(f"\n  {section_label} ({len(items)}):")
            res_map = {}
            for r in resolved[bucket_key[0]][bucket_key[1]]:
                res_map[r["name"].lower()] = r
            for name in items:
                r = res_map.get(name.lower().strip(), {})
                iid = r.get("id")
                tag = r.get("_method", "unknown")
                if iid:
                    canonical = _hpo.symptom_name(iid) if iid.startswith("HP:") else _hpo.disease_name(iid)
                    print(f"    ✓ {name:<40} → {iid}  — {canonical}  ({tag})")
                else:
                    print(f"    ? {name:<40} → UNRESOLVED")

        fh_items = resolved.get("family_history", [])
        if fh_items:
            print(f"\n  FAMILY HISTORY ({len(fh_items)}):")
            for r in fh_items:
                iid = r.get("id")
                tag = r.get("_method", "unknown")
                status = "✓" if iid else "?"
                canonical = _hpo.disease_name(iid) if iid else ""
                if canonical:
                    print(f"    {status} {r['relative']}: {r['name']:<30} → {iid}  — {canonical}  ({tag})")
                else:
                    print(f"    {status} {r['relative']}: {r['name']:<30} → {iid or 'UNRESOLVED'}  ({tag})")

        print()

    except Exception as e:
        print(f"Extraction failed: {e}")
        import traceback; traceback.print_exc()

def cmd_graph(args):
    """Generates and displays the clinical topological relationships by sections and outputs Mermaid code."""
    if not state.patient_hpo_ids and not (hasattr(state, 'active_payload') and state.active_payload.get("family_history")):
        print("No active clinical data available. Run /extract_graph first.")
        return

    # Retrieve top active candidate IDs with display names from the differential list
    candidates = []
    if hasattr(state, 'symbolic_scores') and state.symbolic_scores:
        candidates = [(ds.disease_id if ds.disease_id else ds.disease_name, ds.disease_name) for ds in state.symbolic_scores[:5]]

    # Run the generator to construct and expose graph_engine.G
    chart = graph_engine.generate_mermaid(state.active_payload, candidates)
    G = graph_engine.G

    print("\n" + "="*80)
    print("CLINICAL TOPOLOGICAL RELATIONSHIP MAP")
    print("="*80)

    # 1. Patient Presentation
    print("\n[Patient Presentation]")
    present_nodes = [n for n, d in G.nodes(data=True) if d.get("type") == "present_symptom"]
    absent_nodes = [n for n, d in G.nodes(data=True) if d.get("type") == "absent_symptom"]

    if present_nodes:
        print("  Presents with:")
        for n in sorted(present_nodes):
            name = G.nodes[n].get("name", n)
            print(f"    - {name} ({n})")
    else:
        print("  Presents with: (None)")

    if absent_nodes:
        print("  Explicitly denies (Absent):")
        for n in sorted(absent_nodes):
            name = G.nodes[n].get("name", n)
            print(f"    - {name} ({n})")

    # 2. PMH and Family History
    pmh_nodes = [n for n, d in G.nodes(data=True) if d.get("type") == "pmh_present"]
    fhx_nodes = [n for n, d in G.nodes(data=True) if d.get("type") == "family_history"]

    if pmh_nodes or fhx_nodes:
        print("\n[Clinical History]")
        for n in sorted(pmh_nodes):
            name = G.nodes[n].get("name", n)
            print(f"    - Past Medical History: {name} ({n})")
        for n in sorted(fhx_nodes):
            name = G.nodes[n].get("name", n)
            print(f"    - {name}")

    # 3. Explanations (Candidate Diseases -> Symptoms)
    candidate_nodes = [n for n, d in G.nodes(data=True) if d.get("type") == "ddx_candidate"]
    if candidate_nodes:
        print("\n[Differential Explanations (PrimeKG Weights)]")
        for cand in candidate_nodes:
            cand_name = G.nodes[cand].get("name", cand)
            explained_edges = []
            for u, v, d in G.edges(data=True):
                # Target the explains edges
                if u == cand and d.get("label", "").startswith("explains"):
                    symptom_name = G.nodes[v].get("name", v)
                    weight = d.get("weight")
                    explained_edges.append((symptom_name, v, weight))
            
            if explained_edges:
                print(f"  * {cand_name} ({cand}) explains:")
                # Sort by weight descending (strongest explanations first)
                for s_name, s_id, w in sorted(explained_edges, key=lambda x: x[2] if x[2] is not None else 0.0, reverse=True):
                    w_str = f"{w:.3f}" if w is not None else "1.0"
                    print(f"      - {s_name} ({s_id}) [Likelihood Weight: {w_str}]")

    # 4. Inter-Symptom Connections
    inter_symptom_edges = []
    for u, v, d in G.edges(data=True):
        u_type = G.nodes[u].get("type")
        v_type = G.nodes[v].get("type")
        if u_type in ("present_symptom", "absent_symptom") and v_type in ("present_symptom", "absent_symptom"):
            u_name = G.nodes[u].get("name", u)
            v_name = G.nodes[v].get("name", v)
            rel = d.get("label", "linked_to")
            inter_symptom_edges.append(f"    - {u_name} ({u}) --[{rel}]--> {v_name} ({v})")

    if inter_symptom_edges:
        print("\n[Inter-Symptom Path Associations (PrimeKG)]")
        for edge_str in sorted(inter_symptom_edges):
            print(edge_str)

    print("\n" + "="*80)
    print("MERMAID KNOWLEDGE GRAPH SCHEMA")
    print("="*80)
    print(chart)

def cmd_summarise_chat():
    print("\n[Generating chat summary...]", flush=True)
    conv = state.conversation_text()
    if not conv.strip():
        print("No conversation to summarise.")
        return
    try:
        summary = simple_prompt(
            "You are a clinical summarisation assistant. Create a concise clinical summary "
            "of the following conversation. Include: chief complaint, history of present illness, "
            "key positive findings, and key negative findings (symptoms explicitly denied). "
            "Preserve negation language exactly — write 'Patient denies X' not just omitting X.",
            conv,
            max_tokens=8192,
            temperature=0.3,
        )
        state.chat_summary = summary
        print("\n" + summary)
    except Exception as e:
        print(f"Error: {e}")


def cmd_clinical_note():
    print("\n[Generating clinical note...]", flush=True)
    conv = state.conversation_text()
    if not conv.strip():
        print("No conversation to build a note from.")
        return
    try:
        note = simple_prompt(
            "You are a clinical documentation assistant. Create a structured clinical note "
            "in SOAP format. In the Subjective section, explicitly list both present symptoms "
            "and denied/absent symptoms. Use 'Denies:' as a subsection header for absent symptoms.",
            conv,
            max_tokens=8192,
            temperature=0.3,
        )
        state.clinical_note = note
        print("\n" + note)
    except Exception as e:
        print(f"Error: {e}")


def cmd_ddx():
    print("\n[Generating differential diagnosis...]", flush=True)
    summary = state.chat_summary
    if not summary.strip():
        print("No chat summary available. Run /summarise_chat first.")
        return
    context = summary
    if state.patient_symptoms:
        context += f"\n\nCONFIRMED PRESENT SYMPTOMS: {', '.join(state.patient_symptoms)}"
    if state.absent_symptoms:
        context += f"\n\nEXPLICITLY DENIED SYMPTOMS: {', '.join(state.absent_symptoms)}"
    try:
        ddx_text = simple_prompt(
            DDX_SYSTEM_PROMPT,
            context,
            max_tokens=8192,
            temperature=0.4,
        )
        state.ddx = ddx_text
        print("\n" + ddx_text)
    except Exception as e:
        print(f"Error: {e}")


# cmd_extract_symptoms is deprecated. /extract_symptoms is now routed directly to cmd_extract_graph.

def _display_scores(scores, current_syms=None):
    """Display ranked score table and top FOL strings."""
    print(f"{'Rank':<5} {'Disease (query)':<42} {'MONDO_m':<7} {'KG_m':<6} {'MONDO_h':<7} {'KG_h':<6} {'Source'}")
    print("-" * 82)
    for i, s in enumerate(scores, 1):
        q_name = getattr(s, 'query_name', getattr(s, 'disease_name', ''))
        d_name = getattr(s, 'disease_name', '')
        mm = getattr(s, 'mondo_score', 0.0)
        k_score = getattr(s, 'kg_score', 0.0)
        mh = getattr(s, 'mondo_hybrid', 0.0)
        k_hyb = getattr(s, 'kg_hybrid', 0.0)
        src = getattr(s, 'source', '')

        show_resolved = bool(d_name and d_name != q_name)

        print(f" {i:<3}  {q_name[:40]:<42} {mm:.3f}  {k_score:.3f}  {mh:.3f}  {k_hyb:.3f}  {src}")
        if show_resolved:
            print(f"       \u2192 {d_name[:60]}")

    print("\nFOL strings (top 3):")
    from nsiddx.symbolic_engine import compile_fol_string
    for s in scores[:3]:
        d_name = s.disease_name if hasattr(s, 'disease_name') else s.get('disease_name', '')
        d_id = s.disease_id if hasattr(s, 'disease_id') else s.get('disease_id', '')
        fol_str = s.fol_string if hasattr(s, 'fol_string') else s.get('fol_string', '')

        print(f"\n  [{d_name}]")
        if fol_str:
            print(f"  {fol_str}")


def cmd_score(args):
    from nsiddx.hpo_loader import hpo

    # Merge LLM-generated DDx with manual entries
    diseases = []
    if hasattr(state, 'ddx') and state.ddx:
        print("[Running symbolic scoring on DDx diseases...]")
        last_text = state.ddx

        raw_matches = []

        # 1. Target explicit template lines like "- Diagnosis: Brugada Syndrome"
        for line in last_text.split('\n'):
            if 'diagnosis:' in line.lower():
                parts = line.rsplit(':', 1)
                if len(parts) > 1:
                    cand = parts[1].replace('**', '').strip()
                    if cand:
                        raw_matches.append(cand)

        # 2. If explicit template lines weren't found, fall back to markdown bold regex
        if not raw_matches:
            raw_matches = re.findall(r'(?:^\s*[\d\.\-\*\+]+)?\s*\*\*([^*:\n]+)\*\*', last_text, re.MULTILINE)

        # 3. If still nothing, use standard itemized text-matching character sets
        if not raw_matches:
            for line in last_text.split('\n'):
                line = line.strip()
                m = re.match(r'^[\d\.\-\*\+\s]+\s*([A-Za-z0-9\s\-\(\),]+)', line)
                if m:
                    cand = m.group(1).split(':')[0].split(' - ')[0].strip()
                    raw_matches.append(cand)

        # Filter out structural terms and category headers
        exclude_terms = {"differential diagnosis", "diagnosis", "diagnostics", "diagnostic considerations", "summary", "provisional diagnosis"}
        for match in raw_matches:
            cleaned = match.strip()
            if cleaned.lower() not in exclude_terms and len(cleaned) > 2:
                diseases.append(cleaned)

        print(f"  Parsed {len(diseases)} disease names from DDx text.")

    # Merge manual DDx entries (deduplicated)
    if state.manual_ddx:
        seen_names = {d.lower() for d in diseases}
        for d in state.manual_ddx:
            if d.lower() not in seen_names:
                diseases.append(d)
                seen_names.add(d.lower())
        print(f"  Added {len(state.manual_ddx)} manual DDx entries ({len(diseases)} total).")

    # Filter out excluded DDx entries
    if state.excluded_ddx:
        before = len(diseases)
        diseases = [d for d in diseases if d.lower() not in state.excluded_ddx]
        if len(diseases) < before:
            print(f"  Excluded {before - len(diseases)} removed entries ({len(diseases)} remaining).")

    if not diseases:
        print("No diseases to score. Use /ddx or /add_ddx to add candidates.")
        return

    # Run the MONDO-only symbolic scoring
    from nsiddx.symbolic_engine import score_ddx_diseases_mondo, SymptomSets
    from nsiddx.hpo_loader import hpo

    print("[MONDO Scorer] Loading HPO data...")
    _ = hpo.symptom_name("HP:0000001")
    print(f"[MONDO Scorer] Ready — {len(hpo._id_to_symptom)} symptoms, {len(hpo._synonym_to_id)} surface forms, {len(hpo._profile_for_id)} disease profiles loaded.\n")

    current_syms = SymptomSets(
        present=state.patient_hpo_ids,
        absent=state.absent_hpo_ids
    )

    scores = score_ddx_diseases_mondo(current_syms, diseases)
    state.symbolic_scores = scores

    _display_scores(scores, current_syms)


def cmd_fol(args: list[str]):
    """Render FOL string for current symptom set targeting a specific disease."""
    if not state.patient_hpo_ids and not state.absent_hpo_ids:
        print("No HPO IDs extracted. Run /extract_symptoms first.")
        return

    from nsiddx.symbolic_engine import compile_fol_string
    from nsiddx.hpo_loader import hpo

    if args:
        disease_name = " ".join(args)
        disease_id   = hpo.resolve_disease(disease_name)
        if disease_id:
            # Filter to symptoms relevant to this disease only
            d_present = hpo.disease_present_ids(disease_id)
            d_absent  = hpo.disease_absent_ids(disease_id)
            relevant_present = state.patient_hpo_ids & d_present
            relevant_absent  = state.absent_hpo_ids  & (d_present | d_absent)
            fol = compile_fol_string(relevant_present, relevant_absent, hpo.disease_name(disease_id))
        else:
            fol = compile_fol_string(state.patient_hpo_ids, state.absent_hpo_ids, disease_name)
            print(f"  (Disease '{disease_name}' not found in HPO — showing full symptom set)")
    else:
        # No disease specified — show all symptoms
        fol = compile_fol_string(state.patient_hpo_ids, state.absent_hpo_ids, "?")

    print(f"\nFOL: {fol}")


def cmd_llm_fol(args):
    """Send state.ddx to LLM and ask for one FOL string per diagnosis."""
    if not hasattr(state, 'ddx') or not state.ddx:
        print("No DDx found. Run /ddx first.")
        return
    from nsiddx.llm_client import simple_prompt
    prompt = textwrap.dedent("""\
    You are a clinical FOL (First-Order Logic) generator.

    Given the differential diagnosis text below, output exactly one FOL line per diagnosis
    in this format:

    1. [ (Symptom1) ∧ (Symptom2) ∧ ¬(AbsentSymptom) ] ⇒ Diagnosis Name

    Rules:
    - Use ∧ to join present symptoms, ¬ for denied/absent symptoms.
    - Only include symptoms explicitly mentioned as present or absent in the DDx evidence.
    - Use the exact diagnosis name as it appears in the DDx.
    - One numbered line per diagnosis, nothing else.

    DDx text:
    """)
    context = state.ddx
    print("\n[LLM FOL generation...]")
    result = simple_prompt(prompt, context, max_tokens=4096, temperature=0.3)
    print("\n" + result)


def cmd_extract_fol(args):
    """Extract symptoms via LLM, parse diseases from DDx, print FOL per disease."""
    transcript = "\n".join([f"{m['role']}: {m['content']}" for m in state.chat_history])
    if not transcript.strip():
        print("Chat transcript is empty. Please talk to the assistant first.")
        return
    if not hasattr(state, 'ddx') or not state.ddx:
        print("No DDx found. Run /ddx first.")
        return

    from nsiddx.llm_client import chat
    from nsiddx.symbolic_engine import compile_fol_string

    # 1. Extract symptoms via new pipeline
    print("\n[Extracting symptoms...]")
    try:
        structured_md = chat([
            {"role": "system", "content": STRUCTURE_SUMMARIZE_PROMPT},
            {"role": "user", "content": f"Analyze this conversation history:\n{transcript}"}
        ])
        raw = _parse_extract_response(structured_md)
        from nsiddx.symptom_extractor import advanced_extractor as _ext
        synonym_dict = _ext.synonym_to_hpo
        disease_dict = _ext.disease_to_id
        present_ids = set()
        absent_ids = set()
        for name in raw["presenting_symptoms"]["present"]:
            iid, _ = _resolve_entry(name, "symptom", synonym_dict, disease_dict)
            if iid:
                present_ids.add(iid)
        for name in raw["presenting_symptoms"]["absent"]:
            iid, _ = _resolve_entry(name, "symptom", synonym_dict, disease_dict)
            if iid:
                absent_ids.add(iid)
    except Exception as e:
        print(f"Extraction failed: {e}")
        return

    # 2. Parse disease names from state.ddx
    diseases = _parse_disease_names_from_ddx(state.ddx)
    if not diseases:
        print("No disease names could be parsed from state.ddx.")
        return

    # 3. Generate FOL for each disease (no HPO profile filtering)
    print(f"\nFOL strings ({len(diseases)} diseases, {len(present_ids)} present / {len(absent_ids)} absent HPO IDs):\n")
    for d in diseases:
        fol = compile_fol_string(present_ids, absent_ids, d)
        print(f"  {fol}")


def cmd_score_rare():
    from nsiddx.hpo_loader import hpo
    from nsiddx.symbolic_engine import score_ddx_diseases_mondo, SymptomSets

    if not state.rare_disease_scan_results:
        print("No rare disease scan results. Run /rare_disease_scan first.")
        return

    matches = state.rare_disease_scan_results.get("rare_disease_matches", [])
    if not matches:
        print("No rare disease candidates found.")
        return

    diseases = [m["disease_name"] for m in matches]
    if state.excluded_ddx:
        before = len(diseases)
        diseases = [d for d in diseases if d.lower() not in state.excluded_ddx]
        if len(diseases) < before:
            print(f"  Excluded {before - len(diseases)} removed entries ({len(diseases)} remaining).")
    print(f"[Scoring {len(diseases)} rare disease candidates...]")

    print("[MONDO Scorer] Loading HPO data...")
    _ = hpo.symptom_name("HP:0000001")
    print(f"[MONDO Scorer] Ready \u2014 {len(hpo._id_to_symptom)} symptoms, {len(hpo._synonym_to_id)} surface forms, {len(hpo._profile_for_id)} disease profiles loaded.\n")

    current_syms = SymptomSets(
        present=state.patient_hpo_ids,
        absent=state.absent_hpo_ids
    )

    scores = score_ddx_diseases_mondo(current_syms, diseases)
    state.symbolic_scores = scores
    _display_scores(scores, current_syms)


def cmd_score_kg():
    """
    Score current synthetic (DDx) diseases against PrimeKG only.
    Independent from the MONDO/HPO pipeline.
    """
    from nsiddx.hpo_loader import hpo
    from nsiddx.symbolic_engine import score_ddx_diseases_kg, SymptomSets

    diseases = []
    if hasattr(state, 'ddx') and state.ddx:
        print("[Running PrimeKG-only scoring on DDx diseases...]")
        last_text = state.ddx

        raw_matches = []
        for line in last_text.split('\n'):
            if 'diagnosis:' in line.lower():
                parts = line.rsplit(':', 1)
                if len(parts) > 1:
                    cand = parts[1].replace('**', '').strip()
                    if cand:
                        raw_matches.append(cand)

        if not raw_matches:
            raw_matches = re.findall(r'(?:^\s*[\d\.\-\*\+]+)?\s*\*\*([^*:\n]+)\*\*', last_text, re.MULTILINE)

        if not raw_matches:
            for line in last_text.split('\n'):
                line = line.strip()
                m = re.match(r'^[\d\.\-\*\+\s]+\s*([A-Za-z0-9\s\-\(\),]+)', line)
                if m:
                    cand = m.group(1).split(':')[0].split(' - ')[0].strip()
                    raw_matches.append(cand)

        exclude_terms = {"differential diagnosis", "diagnosis", "diagnostics", "diagnostic considerations", "summary", "provisional diagnosis"}
        for match in raw_matches:
            cleaned = match.strip()
            if cleaned.lower() not in exclude_terms and len(cleaned) > 2:
                diseases.append(cleaned)
        print(f"  Parsed {len(diseases)} disease names from DDx text.")

    if state.manual_ddx:
        seen_names = {d.lower() for d in diseases}
        for d in state.manual_ddx:
            if d.lower() not in seen_names:
                diseases.append(d)
                seen_names.add(d.lower())

    if not diseases:
        print("No diseases to score. Use /ddx or /add_ddx to add candidates.")
        return

    current_syms = SymptomSets(
        present=state.patient_hpo_ids,
        absent=state.absent_hpo_ids
    )

    kg_syms = None
    try:
        from nsiddx.scanner import scanner
        scanner._load()
        if scanner._loaded:
            kg_syms = {k: set(v) for k, v in scanner.disease_symptoms.items()}
    except Exception:
        pass

    scores = score_ddx_diseases_kg(current_syms, diseases, kg_syms or {})
    state.symbolic_scores = scores
    _display_scores(scores, current_syms)


def _display_hybrid_ranking(scores, source_label, hybrid_attr):
    """Display top 5 by hybrid score from an all-disease ranking."""
    top5 = sorted(scores, key=lambda x: getattr(x, hybrid_attr), reverse=True)[:5]

    print(f"\n=== Top 5 by {source_label} Hybrid Score ===")
    print(f"{'Rank':<5} {'Disease':<42} {'Score':<7} {'Matched':<8} {'Contradicted'}")
    print("-" * 75)
    for i, s in enumerate(top5, 1):
        hc = getattr(s, hybrid_attr)
        print(f" {i:<3}  {s.disease_name[:40]:<42} {hc:<7.3f} {len(s.matched_symptoms):<8} {len(s.contradicted)}")


def _display_matrix_ranking(scores, source_label, matrix_attr):
    """Display top 5 by matrix score from an all-disease ranking."""
    print(f"\n=== Top 5 by {source_label} Matrix Score ===")
    print(f"{'Rank':<5} {'Disease':<42} {'Score':<7} {'Matched':<8} {'Contradicted'}")
    print("-" * 75)
    for i, s in enumerate(scores[:5], 1):
        mc = getattr(s, matrix_attr)
        print(f" {i:<3}  {s.disease_name[:40]:<42} {mc:<7.3f} {len(s.matched_symptoms):<8} {len(s.contradicted)}")


def _mondo_scoring_preamble():
    """Common setup for ddx_mondo and ddx_mondo_matrix.  Returns (SymptomSets, list[DiseaseScore]) or None."""
    from nsiddx.symbolic_engine import rank_all_mondo_diseases, SymptomSets
    if not state.patient_hpo_ids and not state.absent_hpo_ids:
        print("No patient symptoms available. Run /extract_symptoms or /add_symptom first.")
        return None
    current_syms = SymptomSets(present=state.patient_hpo_ids, absent=state.absent_hpo_ids)
    scores = rank_all_mondo_diseases(current_syms)
    if not scores:
        print("No diseases scored.")
        return None
    return current_syms, scores


def _kg_scoring_preamble():
    """Common setup for ddx_kg and ddx_kg_matrix.  Returns (SymptomSets, list[DiseaseScore]) or None."""
    from nsiddx.symbolic_engine import rank_all_kg_diseases, SymptomSets
    if not state.patient_hpo_ids and not state.absent_hpo_ids:
        print("No patient symptoms available. Run /extract_symptoms or /add_symptom first.")
        return None
    try:
        from nsiddx.scanner import scanner
        scanner._load(kg_only=True)
        if not scanner._loaded:
            print("PrimeKG data not available.")
            return None
        kg_syms = {k: set(v) for k, v in scanner.disease_symptoms.items()}
    except Exception as e:
        print(f"Failed to load PrimeKG data: {e}")
        return None
    current_syms = SymptomSets(present=state.patient_hpo_ids, absent=state.absent_hpo_ids)
    scores = rank_all_kg_diseases(current_syms, kg_syms)
    if not scores:
        print("No diseases scored.")
        return None
    return current_syms, scores


def cmd_ddx_mondo(args):
    """Rank all MONDO diseases — top 5 by hybrid score."""
    preamble = _mondo_scoring_preamble()
    if preamble is None:
        return
    _current_syms, scores = preamble
    state.symbolic_scores = sorted(scores, key=lambda x: x.mondo_hybrid, reverse=True)
    _display_hybrid_ranking(state.symbolic_scores, "MONDO", "mondo_hybrid")
    print(f"\n({len(scores):,} diseases scored from MONDO database)")


def cmd_ddx_mondo_matrix(args):
    """Rank all MONDO diseases — top 5 by matrix score."""
    preamble = _mondo_scoring_preamble()
    if preamble is None:
        return
    _current_syms, scores = preamble
    state.symbolic_scores = scores  # already sorted by mondo_score
    _display_matrix_ranking(state.symbolic_scores, "MONDO", "mondo_score")
    print(f"\n({len(scores):,} diseases scored from MONDO database)")


def cmd_ddx_kg(args):
    """Rank all PrimeKG diseases — top 5 by hybrid score."""
    preamble = _kg_scoring_preamble()
    if preamble is None:
        return
    _current_syms, scores = preamble
    state.symbolic_scores = sorted(scores, key=lambda x: x.kg_hybrid, reverse=True)
    _display_hybrid_ranking(state.symbolic_scores, "KG", "kg_hybrid")
    print(f"\n({len(scores):,} diseases scored from PrimeKG database)")


def cmd_ddx_kg_matrix(args):
    """Rank all PrimeKG diseases — top 5 by matrix score."""
    preamble = _kg_scoring_preamble()
    if preamble is None:
        return
    _current_syms, scores = preamble
    state.symbolic_scores = scores  # already sorted by kg_score
    _display_matrix_ranking(state.symbolic_scores, "KG", "kg_score")
    print(f"\n({len(scores):,} diseases scored from PrimeKG database)")


def cmd_adj_score(args):
    """
    Runs adjacency matrix-based scoring using the graph engine.
    Calculates: Sum(Weight_ij * Patient_Status_i) for each disease j.
    """
    if not hasattr(state, 'active_payload') or not state.active_payload:
        print("No clinical payload. Run /extract_graph first.")
        return

    print("\n[Running adjacency matrix scoring...]")

    # 1. Define Patient Vector (Present = 1, Absent = -1)
    present_ids = {s["id"] for s in state.active_payload["presenting_symptoms"]["present"]}
    absent_ids = {s["id"] for s in state.active_payload["presenting_symptoms"]["absent"]}

    # 2. Get the graph and all nodes
    # We assume graph_engine has access to the full graph structure
    G = graph_engine.G # Ensure your graph_engine exposes the graph object G

    # 3. Score candidates
    scores = []
    # Identify candidate disease nodes (those labeled as ddx_candidate)
    candidates = [n for n, d in G.nodes(data=True) if d.get("group") == "ddx_candidate"]

    for d_node in candidates:
        disease_name = G.nodes[d_node].get("name", d_node)
        score = 0

        # Iterate over neighbors (symptoms) that point to this disease
        # Looking for incoming edges (s -> d_node)
        for s_node in G.predecessors(d_node):
            weight = G.edges[s_node, d_node].get("weight", 1.0)

            if s_node in present_ids:
                score += weight  # Confirmed symptom adds to score
            elif s_node in absent_ids:
                score -= (weight * 2) # Contradiction (Pertinent Negative) penalizes heavily

        scores.append({"disease_name": disease_name, "score": score})

    # 4. Sort and Display
    scores.sort(key=lambda x: x["score"], reverse=True)

    print(f"{'Rank':<5} {'Disease':<45} {'Adjacency Score':>15}")
    print("-" * 65)
    for i, s in enumerate(scores, 1):
        print(f"{i:<5} {s['disease_name']:<45} {s['score']:>15.2f}")

def cmd_ask():
    print("\n[Generating ranked clarifying questions...]", flush=True)
    if not state.symbolic_scores:
        print("No symbolic scores available. Run /score first.")
        return
    try:
        from nsiddx.symbolic_engine import generate_askable_list

        confirmed = state.patient_hpo_ids | state.absent_hpo_ids
        askable   = generate_askable_list(
            state.symbolic_scores,
            confirmed_hpo_ids=confirmed,
            top_diseases=5,
            questions_per_disease=5,
        )

        if not askable:
            print("  No additional symptoms to ask about.")
            return

        print(f"\nTop clarifying questions (ranked by differentiating power):\n")
        for i, item in enumerate(askable[:10], 1):
            diseases = ", ".join(item["disease_names"][:3])
            reason   = "confirm presence" if item["reason"] == "confirm_present" else "confirm absence"
            print(f"  {i:>2}. [{item['hpo_id']}] {item['symptom_name']}")
            print(f"      Differentiates {item['differentiates_count']} disease(s): {diseases}")
            print(f"      Action: {reason}")
            print()

    except Exception as e:
        print(f"Failed: {e}")
        import traceback; traceback.print_exc()


def _run_scan(context: str):
    from nsiddx.scanner import scanner
    try:
        # Pass HPO ID list as patient symptoms if available,
        # otherwise fall back to symptom name strings
        if state.patient_hpo_ids:
            from nsiddx.hpo_loader import hpo
            symptom_list = [hpo.symptom_name(h) for h in state.patient_hpo_ids]
        else:
            symptom_list = state.patient_symptoms

        results = scanner.scan(context, symptom_list)
        state.rare_disease_scan_results = results
        print(f"\n{results['scan_summary']}")
        for i, m in enumerate(results["rare_disease_matches"], 1):
            print(f"\n  {i}. {m['disease_name']}")
            print(f"     Confidence : {m['confidence']}")
            if m["matching_symptoms"]:
                print(f"     Matching   : {', '.join(m['matching_symptoms'][:5])}")
    except Exception as e:
        print(f"Scan failed: {e}")


def cmd_rare_disease_scan():
    print("\n[Running rare disease scan...]", flush=True)
    if not state.chat_summary.strip():
        print("No chat summary available. Run /summarise_chat first.")
        return
    _run_scan(state.chat_summary)


def cmd_rare_disease_scan_deep():
    print("\n[Running rare disease scan (deep)...]", flush=True)
    if not state.chat_summary.strip():
        print("No chat summary available. Run /summarise_chat first.")
        return
    context = state.chat_summary
    if state.ddx.strip():
        context += f"\n\nDIFFERENTIAL DIAGNOSIS:\n{state.ddx}"
    _run_scan(context)


def cmd_check(args: list[str]):
    target = args[0].lower() if args else "all"

    if target in ("summary", "all"):
        print("CHAT SUMMARY:")
        print(state.chat_summary or "(empty)")
        print()

    if target in ("note", "all"):
        print("CLINICAL NOTE:")
        print(state.clinical_note or "(empty)")
        print()

    if target in ("ddx", "all"):
        print("DIFFERENTIAL DIAGNOSIS (LLM):")
        print(state.ddx or "(empty)")
        if state.manual_ddx:
            print(f"\nMANUAL DDx ENTRIES ({len(state.manual_ddx)}):")
            for i, d in enumerate(state.manual_ddx, 1):
                print(f"  {i}. {d}")
        print()

    if target in ("symptoms", "all"):
        print(f"PRESENT SYMPTOMS ({len(state.patient_hpo_ids)} HPO IDs):")
        if state.patient_hpo_ids:
            from nsiddx.hpo_loader import hpo
            for hid in sorted(state.patient_hpo_ids):
                print(f"  {hid}  {hpo.symptom_name(hid)}")
        else:
            print("  (none)")
        print(f"\nABSENT SYMPTOMS ({len(state.absent_hpo_ids)} HPO IDs):")
        if state.absent_hpo_ids:
            from nsiddx.hpo_loader import hpo
            for hid in sorted(state.absent_hpo_ids):
                print(f"  {hid}  ¬{hpo.symptom_name(hid)}")
        else:
            print("  (none)")
        print()

    if target in ("score", "all"):
        print("SYMBOLIC SCORES:")
        if state.symbolic_scores:
            for i, ds in enumerate(state.symbolic_scores, 1):
                print(f"  {i}. {ds.disease_name} — matrix mondo: {ds.mondo_score}, kg: {ds.kg_score}  "
                      f"hybrid mondo: {ds.mondo_hybrid}, kg: {ds.kg_hybrid}")
        else:
            print("  (none — run /score)")
        print()

    if target in ("scan", "all"):
        print("RARE DISEASE SCAN:")
        if state.rare_disease_scan_results:
            r = state.rare_disease_scan_results
            print(f"  {r['scan_summary']}")
            for i, m in enumerate(r["rare_disease_matches"], 1):
                print(f"  {i}. {m['disease_name']}  "
                      f"(confidence: {m['confidence']})")
        else:
            print("  (none)")
        print()

    if target in ("history", "all"):
        print(f"CHAT HISTORY ({len(state.chat_history)} messages):")
        for msg in state.chat_history[-6:]:
            role    = msg["role"][0].upper()
            content = msg["content"][:100]
            print(f"  {role}: {content}" + ("..." if len(msg["content"]) > 100 else ""))
        if len(state.chat_history) > 6:
            print(f"  ... and {len(state.chat_history) - 6} more")


def cmd_patient(args: list[str]):
    if not args:
        print("Usage: /patient <name> [symptom1, symptom2, ...]")
        return
    state.patient_name = args[0]
    if len(args) > 1:
        raw = " ".join(args[1:])
        raw_symptoms = [s.strip() for s in raw.split(",") if s.strip()]
        # Rebuild active_payload present from raw symptoms
        present = []
        try:
            from nsiddx.hpo_loader import hpo
            for sf in raw_symptoms:
                hid = hpo.resolve_symptom(sf)
                present.append({"id": hid if hid else "", "name": sf})
        except Exception:
            for sf in raw_symptoms:
                present.append({"id": "", "name": sf})
        state.active_payload["presenting_symptoms"]["present"] = present
        _sync_payload_to_symptoms()
    print(f"Patient set: {state.patient_name}")
    if state.patient_symptoms:
        print(f"Symptoms: {', '.join(state.patient_symptoms)}")
    if state.patient_hpo_ids:
        print(f"Resolved HPO IDs: {len(state.patient_hpo_ids)}")


def cmd_add_symptom(args: list[str]):
    if not args:
        print("Usage: /add_symptom <symptom name>")
        return
    try:
        from nsiddx.hpo_loader import hpo
    except Exception:
        print("HPO loader not available.")
        return
    name = " ".join(args)
    hid = hpo.resolve_symptom(name)
    state.active_payload["presenting_symptoms"]["present"].append({
        "id": hid if hid else "",
        "name": name,
    })
    _sync_payload_to_symptoms()
    if hid:
        print(f"Added: {name}  →  {hid}  ({hpo.symptom_name(hid)})")
    else:
        print(f"Added (unresolved): {name}")


def cmd_add_absent_symptom(args: list[str]):
    if not args:
        print("Usage: /add_absent_symptom <symptom name>")
        return
    try:
        from nsiddx.hpo_loader import hpo
    except Exception:
        print("HPO loader not available.")
        return
    name = " ".join(args)
    hid = hpo.resolve_symptom(name)
    state.active_payload["presenting_symptoms"]["absent"].append({
        "id": hid if hid else "",
        "name": name,
    })
    _sync_payload_to_symptoms()
    if hid:
        print(f"Added absent: {name}  →  {hid}  ({hpo.symptom_name(hid)})")
    else:
        print(f"Added absent (unresolved): {name}")


def cmd_delete_symptom(args: list[str]):
    present = state.active_payload["presenting_symptoms"]["present"]
    absent = state.active_payload["presenting_symptoms"]["absent"]
    combined = [s["name"] for s in present] + [f"¬{s['name']}" for s in absent]
    n_present = len(present)
    if not combined:
        print("No symptoms to delete.")
        return

    if args:
        indices = []
        for a in args:
            for token in a.replace(",", " ").split():
                try:
                    indices.append(int(token) - 1)
                except ValueError:
                    pass
    else:
        print("Symptoms:")
        for i, s in enumerate(combined, 1):
            print(f"  {i}. {s}")
        raw = input("Enter numbers to delete (comma/space separated): ").strip()
        if not raw:
            return
        indices = []
        for token in raw.replace(",", " ").split():
            try:
                indices.append(int(token) - 1)
            except ValueError:
                pass

    removed_present = []
    removed_absent = []
    for idx in sorted(set(indices), reverse=True):
        if 0 <= idx < len(combined):
            if idx < n_present:
                s = present.pop(idx)
                removed_present.append(s["name"])
            else:
                s = absent.pop(idx - n_present)
                removed_absent.append(s["name"])

    _sync_payload_to_symptoms()
    if removed_present:
        print(f"Removed present: {', '.join(removed_present)}")
    if removed_absent:
        print(f"Removed absent: {', '.join(removed_absent)}")


def cmd_add_ddx(args: list[str]):
    if not args:
        print("Usage: /add_ddx <disease name>")
        return
    name = " ".join(args)
    state.manual_ddx.append(name)
    print(f"Added to DDx list: {name}")


def cmd_remove_ddx(args: list[str]):
    # Parse current LLM DDx entries and deduplicate against manual + excluded
    parsed = []
    if state.ddx:
        parsed = [d for d in _parse_disease_names_from_ddx(state.ddx)
                  if d.lower() not in state.excluded_ddx]

    # Manual entries (not in excluded)
    manual = [d for d in state.manual_ddx if d.lower() not in state.excluded_ddx]

    if not parsed and not manual:
        print("No DDx entries found (run /ddx or /add_ddx first).")
        return

    combined = []
    combined.extend(parsed)
    n_parsed = len(parsed)
    combined.extend(manual)

    if args:
        indices = []
        for a in args:
            for token in a.replace(",", " ").split():
                try:
                    indices.append(int(token) - 1)
                except ValueError:
                    pass
    else:
        if parsed:
            print("Parsed from DDx:")
            for i, d in enumerate(parsed, 1):
                print(f"  {i}. {d}")
        if manual:
            start = n_parsed + 1
            print(f"Manual entries:")
            for i, d in enumerate(manual, start):
                print(f"  {i}. {d}")
        raw = input("Enter numbers to remove (comma/space separated): ").strip()
        if not raw:
            return
        indices = []
        for token in raw.replace(",", " ").split():
            try:
                indices.append(int(token) - 1)
            except ValueError:
                pass

    removed = []
    for idx in sorted(set(indices), reverse=True):
        if 0 <= idx < len(combined):
            name = combined[idx]
            if idx < n_parsed:
                # LLM-parsed entry → track as excluded
                state.excluded_ddx.add(name.lower())
                removed.append(f"{name} (parsed, excluded)")
            else:
                # Manual entry → pop from list
                manual_idx = idx - n_parsed
                if 0 <= manual_idx < len(state.manual_ddx):
                    rm = state.manual_ddx.pop(manual_idx)
                    removed.append(f"{rm} (manual)")

    if removed:
        print(f"Removed from DDx list: {', '.join(removed)}")


def cmd_emergency(args: list[str]):
    if not args:
        print("Usage: /emergency <description>")
        return
    desc = " ".join(args)
    print("=" * 62)
    print("EMERGENCY PROTOCOL ACTIVATED")
    print(f"Threat: {desc}")
    print("Immediate actions:")
    print("  1. Alert attending healthcare practitioner immediately")
    print("  2. Call local emergency services if no practitioner present")
    print("  3. Provide basic first aid if trained")
    print("  4. Stay with the patient")
    print("=" * 62)


# ---------------------------------------------------------------------------
# Command dispatch
# ---------------------------------------------------------------------------

COMMANDS = {
    "/help":                  lambda a: show_help(),
    "/summarise_chat":        lambda a: cmd_summarise_chat(),
    "/clinical_note":         lambda a: cmd_clinical_note(),
    "/ddx":                   lambda a: cmd_ddx(),
    "/extract_symptoms":      lambda a: cmd_extract_graph(a),
    "/score":                 lambda a: cmd_score(a),
    "/ddx_mondo":             lambda a: cmd_ddx_mondo(a),
    "/ddx_mondo_matrix":      lambda a: cmd_ddx_mondo_matrix(a),
    "/ddx_hpo":               lambda a: cmd_ddx_mondo(a),
    "/ddx_hpo_matrix":        lambda a: cmd_ddx_mondo_matrix(a),
    "/ddx_kg":                lambda a: cmd_ddx_kg(a),
    "/ddx_kg_matrix":         lambda a: cmd_ddx_kg_matrix(a),
    "/score_rare":            lambda a: cmd_score_rare(),
    "/score_kg":              lambda a: cmd_score_kg(),
    "/fol":                   lambda a: cmd_fol(a),
    "/llm_fol":               lambda a: cmd_llm_fol(a),
    "/extract_fol":           lambda a: cmd_extract_fol(a),
    "/ask":                   lambda a: cmd_ask(),
    "/rare_disease_scan":     lambda a: cmd_rare_disease_scan(),
    "/rare_disease_scan_deep":lambda a: cmd_rare_disease_scan_deep(),
    "/check":                 lambda a: cmd_check(a),
    "/patient":               lambda a: cmd_patient(a),
    "/add_symptom":           lambda a: cmd_add_symptom(a),
    "/add_absent_symptom":    lambda a: cmd_add_absent_symptom(a),
    "/delete_symptom":        lambda a: cmd_delete_symptom(a),
    "/remove_symptom":        lambda a: cmd_delete_symptom(a),
    "/add_ddx":               lambda a: cmd_add_ddx(a),
    "/remove_ddx":            lambda a: cmd_remove_ddx(a),
    "/emergency":             lambda a: cmd_emergency(a),
    "/clear":                 lambda a: (state.chat_history.clear(),
                                         print("Chat history cleared.")),
    "/exit":                  lambda a: sys.exit(0),
    "/quit":                  lambda a: sys.exit(0),
    "/extract_graph":         lambda a: cmd_extract_graph(a),
    "/graph":                 lambda a: cmd_graph(a),
}


def handle_command(line: str):
    parts = line.split()
    cmd   = parts[0].lower()
    args  = parts[1:]
    handler = COMMANDS.get(cmd)
    if handler:
        handler(args)
    else:
        print(f"Unknown command: {cmd}. Type /help")


def handle_chat(text: str):
    state.add_user(text)
    messages = [{"role": "system", "content": INTERVIEW_SYSTEM_PROMPT}]
    messages.extend(state.chat_history)
    print("\n[Agent thinking...]", end="", flush=True)
    try:
        response = chat(messages)
        print("\r" + " " * 20 + "\r", end="", flush=True)
        state.add_assistant(response)
        print(response)
    except Exception as e:
        print(f"\rError: {e}")


def main():
    print_banner()
    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break
        if not line:
            continue
        if line.startswith("/"):
            handle_command(line)
        else:
            handle_chat(line)


if __name__ == "__main__":
    main()
