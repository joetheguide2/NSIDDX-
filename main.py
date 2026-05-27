#!/usr/bin/env python3
"""
main.py — NSIDDx+ CLI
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
from pathlib import Path
from datetime import datetime

from llm_client import chat, simple_prompt

HERE    = Path(__file__).parent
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
Include at least 4 entries.
Never recommend treatments or tests.
""")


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
    Looks for lines matching: N. ... → ... → Disease Name
    Falls back to extracting capitalised multi-word phrases.
    """
    names = []
    # Pattern: numbered entry ending in "→ Disease Name" or "-> Disease Name"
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
      /score                       Run symbolic scoring on DDx diseases
      /fol [disease_name]          Render FOL string for current symptoms + disease
      /ask                         Generate ranked clarifying questions from top DDx
      /rare_disease_scan           Run rare disease scanner (from summary)
      /rare_disease_scan_deep      Run rare disease scanner (summary + DDx)
      /check [field]               Show state: summary|note|ddx|symptoms|score|scan|all
      /patient <name> [symptoms]   Set patient name and initial symptom strings
      /clear                       Clear chat history
      /emergency <description>     Emergency protocol
      /exit                        Exit
    """))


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
            max_tokens=1024,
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
            max_tokens=1536,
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


def cmd_extract_symptoms():
    print("\n[Extracting symptoms with MedSpacy + HPO resolution...]", flush=True)
    text = state.chat_summary or state.conversation_text()
    if not text.strip():
        print("No text to extract symptoms from.")
        return
    try:
        from symptom_extractor import extractor, cache_symptom
        present, absent = extractor.extract(text)

        # Update state — merge with existing, dedup by HPO ID
        existing_p = {h for h in state.patient_hpo_ids}
        existing_a = {h for h in state.absent_hpo_ids}

        new_present = [e for e in present if e["hpo_id"] not in existing_p]
        new_absent  = [e for e in absent  if e["hpo_id"] not in existing_a]

        state.patient_hpo_ids.update(e["hpo_id"] for e in present)
        state.absent_hpo_ids.update(e["hpo_id"]  for e in absent)
        state.patient_symptoms = list({e["hpo_name"] for e in present} |
                                       set(state.patient_symptoms))
        state.absent_symptoms  = list({e["hpo_name"] for e in absent} |
                                       set(state.absent_symptoms))

        print(f"\nPresent symptoms ({len(state.patient_hpo_ids)} total HPO IDs):")
        for e in sorted(present, key=lambda x: x["hpo_name"]):
            marker = " [NEW]" if e["hpo_id"] not in existing_p else ""
            print(f"  {e['hpo_id']}  {e['hpo_name']:<40} (from: '{e['text']}'){marker}")

        print(f"\nAbsent symptoms ({len(state.absent_hpo_ids)} total HPO IDs):")
        for e in sorted(absent, key=lambda x: x["hpo_name"]):
            marker = " [NEW]" if e["hpo_id"] not in existing_a else ""
            print(f"  {e['hpo_id']}  ¬{e['hpo_name']:<39} (from: '{e['text']}'){marker}")

        if not present and not absent:
            print("  No symptoms resolved to HPO IDs.")
            print("  Tip: run /summarise_chat first to get cleaner text for extraction.")

    except Exception as e:
        print(f"Extraction failed: {e}")
        import traceback; traceback.print_exc()


def cmd_score():
    print("\n[Running symbolic scoring on DDx diseases...]", flush=True)
    if not state.ddx.strip():
        print("No DDx available. Run /ddx first.")
        return
    if not state.patient_hpo_ids:
        print("No HPO IDs extracted. Run /extract_symptoms first.")
        return
    try:
        from symbolic_engine import score_ddx_diseases, SymptomSets

        disease_names = _parse_disease_names_from_ddx(state.ddx)
        if not disease_names:
            print("Could not parse disease names from DDx output.")
            return

        print(f"  Parsed {len(disease_names)} disease names from DDx.")

        symptoms = SymptomSets(
            present=state.patient_hpo_ids,
            absent=state.absent_hpo_ids,
        )

        # Try to pass KG disease symptoms from scanner if loaded
        kg_syms = None
        try:
            from scanner import scanner
            if scanner._loaded:
                kg_syms = {k: set(v) for k, v in scanner.disease_symptoms.items()}
        except Exception:
            pass

        scores = score_ddx_diseases(symptoms, disease_names, kg_disease_symptoms=kg_syms)
        state.symbolic_scores = scores

        print(f"\n{'Rank':<5} {'Disease':<45} {'HPO':>6} {'KG':>6} {'Comb':>6} {'Source'}")
        print("-" * 80)
        for i, ds in enumerate(scores, 1):
            print(f"  {i:<4} {ds.disease_name[:44]:<45} "
                  f"{ds.hpo_score:>6.3f} {ds.kg_score:>6.3f} "
                  f"{ds.combined_score:>6.3f} {ds.source}")
            if ds.matched_symptoms:
                print(f"       Matched: {', '.join(ds.matched_symptoms[:4])}")
            if ds.contradicted:
                print(f"       ⚠ Contradicted by patient denial: {', '.join(ds.contradicted[:3])}")

        print(f"\nFOL strings (top 3):")
        for ds in scores[:3]:
            print(f"\n  [{ds.disease_name}]")
            # Wrap long FOL strings
            fol_lines = textwrap.wrap(ds.fol_string, width=72, subsequent_indent="    ")
            for line in fol_lines:
                print(f"  {line}")

    except Exception as e:
        print(f"Scoring failed: {e}")
        import traceback; traceback.print_exc()


def cmd_fol(args: list[str]):
    """Render FOL string for current symptom set targeting a specific disease."""
    if not state.patient_hpo_ids and not state.absent_hpo_ids:
        print("No HPO IDs extracted. Run /extract_symptoms first.")
        return

    from symbolic_engine import compile_fol_string
    from hpo_loader import hpo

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


def cmd_ask():
    print("\n[Generating ranked clarifying questions...]", flush=True)
    if not state.symbolic_scores:
        print("No symbolic scores available. Run /score first.")
        return
    try:
        from symbolic_engine import generate_askable_list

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
    from scanner import scanner
    try:
        # Pass HPO ID list as patient symptoms if available,
        # otherwise fall back to symptom name strings
        if state.patient_hpo_ids:
            from hpo_loader import hpo
            symptom_list = [hpo.symptom_name(h) for h in state.patient_hpo_ids]
        else:
            symptom_list = state.patient_symptoms

        results = scanner.scan(context, symptom_list)
        state.rare_disease_scan_results = results
        print(f"\n{results['scan_summary']}")
        print(f"  Plausible: {results['plausible_count']}, Uncertain: {results['uncertain_count']}")
        for i, m in enumerate(results["rare_disease_matches"], 1):
            print(f"\n  {i}. {m['disease_name']}")
            print(f"     Confidence : {m['confidence']}  |  Judgment: {m['llm_judgment']}")
            if m["matching_symptoms"]:
                print(f"     Matching   : {', '.join(m['matching_symptoms'][:5])}")
            if m.get("llm_reasoning"):
                print(f"     Reasoning  : {m['llm_reasoning'][:120]}")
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
        print("DIFFERENTIAL DIAGNOSIS:")
        print(state.ddx or "(empty)")
        print()

    if target in ("symptoms", "all"):
        print(f"PRESENT SYMPTOMS ({len(state.patient_hpo_ids)} HPO IDs):")
        if state.patient_hpo_ids:
            from hpo_loader import hpo
            for hid in sorted(state.patient_hpo_ids):
                print(f"  {hid}  {hpo.symptom_name(hid)}")
        else:
            print("  (none)")
        print(f"\nABSENT SYMPTOMS ({len(state.absent_hpo_ids)} HPO IDs):")
        if state.absent_hpo_ids:
            from hpo_loader import hpo
            for hid in sorted(state.absent_hpo_ids):
                print(f"  {hid}  ¬{hpo.symptom_name(hid)}")
        else:
            print("  (none)")
        print()

    if target in ("score", "all"):
        print("SYMBOLIC SCORES:")
        if state.symbolic_scores:
            for i, ds in enumerate(state.symbolic_scores, 1):
                print(f"  {i}. {ds.disease_name} — combined: {ds.combined_score} "
                      f"(hpo: {ds.hpo_score}, kg: {ds.kg_score})")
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
                      f"(confidence: {m['confidence']}, judgment: {m['llm_judgment']})")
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
        state.patient_symptoms = raw_symptoms
        # Try to resolve to HPO IDs immediately
        try:
            from hpo_loader import hpo
            for sf in raw_symptoms:
                hid = hpo.resolve_symptom(sf)
                if hid:
                    state.patient_hpo_ids.add(hid)
        except Exception:
            pass
    print(f"Patient set: {state.patient_name}")
    if state.patient_symptoms:
        print(f"Symptoms: {', '.join(state.patient_symptoms)}")
    if state.patient_hpo_ids:
        print(f"Resolved HPO IDs: {len(state.patient_hpo_ids)}")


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
    "/extract_symptoms":      lambda a: cmd_extract_symptoms(),
    "/score":                 lambda a: cmd_score(),
    "/fol":                   lambda a: cmd_fol(a),
    "/ask":                   lambda a: cmd_ask(),
    "/rare_disease_scan":     lambda a: cmd_rare_disease_scan(),
    "/rare_disease_scan_deep":lambda a: cmd_rare_disease_scan_deep(),
    "/check":                 lambda a: cmd_check(a),
    "/patient":               lambda a: cmd_patient(a),
    "/emergency":             lambda a: cmd_emergency(a),
    "/clear":                 lambda a: (state.chat_history.clear(),
                                         print("Chat history cleared.")),
    "/exit":                  lambda a: sys.exit(0),
    "/quit":                  lambda a: sys.exit(0),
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
