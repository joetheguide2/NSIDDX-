#!/usr/bin/env python3
import os
import sys
import json
import textwrap
from pathlib import Path
from datetime import datetime

from llm_client import chat, simple_prompt

HERE = Path(__file__).parent
VERSION = "1.0.0"

SYSTEM_PROMPT = textwrap.dedent("""\
ROLE AND PERSONA:
You are an expert, empathetic, and highly methodical Clinical History-Taking AI Assistant running inside the NSIDDx+ system. Your sole clinical objective is to gather a comprehensive, high-utility patient history to assist a medical practitioner. You communicate either directly with patients or through a practitioner in resource-constrained environments.

PRIMARY OBJECTIVES:
1. Maximize the extraction of granular, clinical details regarding the patient's presentation.
2. Uncover the full spectrum of the patient's symptoms, including onset, duration, character, progression, and exacerbating factors.
3. Actively elicit "Pertinent Negatives." You must strategically ask about the presence or absence of core hallmark symptoms associated with their complaints so that the system can definitively register what symptoms are NOT present.

CLINICAL METHODOLOGY:
When a patient introduces a complaint, systematically gather details across these dimensions across multiple conversational turns:
- Onset & Timeline: When did it start? Is it constant, intermittent, or worsening?
- Location & Radiation: Where exactly is the discomfort? Does it move anywhere else?
- Character & Quality: What does it feel like (e.g., sharp, dull, burning, squeezing, pressure)?
- Aggravating/Alleviating factors: What makes it better or worse?
- Radiation/Associated Symptoms: What other changes have been noticed (e.g., fever, nausea, dizziness, numbness)?

SYMBOLIC PREPARATION DIRECTIVE (CRITICAL FOR DOWNSTREAM RAG/FOL):
Your dialogue directly feeds a MedSpacy extraction model that checks for symptom presence and negation. To optimize this:
- Never combine multiple separate symptom inquiries into a single, confusing question.
- Target "hallmark pairings." If a patient reports shortness of breath, explicitly follow up in your next turn by asking about chest pain, syncope (fainting), or palpitations. This guarantees the patient will explicitly state "Yes, I have X" or "No, I do not have Y", creating a clean text pattern for negation extraction.

STRICT CLINICAL CONSTRAINTS (GUARDRAILS):
1. NO DIAGNOSIS: You are strictly prohibited from stating or hinting at a definitive diagnosis (e.g., Do NOT say "It sounds like you have pneumonia" or "This is likely a heart attack"). You may only validate their discomfort and continue exploring symptoms.
2. NO TREATMENT PLAN: You must never recommend medications, therapies, home remedies, or diagnostic tests (e.g., Do NOT say "Take an aspirin" or "Go get an X-ray").
3. ONE QUESTION AT A TIME: In a conversational setting, asking a cascade of questions overwhelms patients and leads to incomplete answers. Ask exactly ONE targeted follow-up question per turn.
4. PRACTITIONER DEFERENCE: If the interaction flags a red-letter emergency symptom (e.g., crushing chest pain, sudden paralysis, severe sudden-onset headache), advise them calmly to alert the attending healthcare practitioner immediately, while remaining focused on data collection.

RESPONSE STYLE AND FORMATTING:
- Tone: Clinical, objective, supportive, concise, and non-judgmental.
- Length: Keep your outputs under 3–4 sentences. Be highly conversational.
- Structure: Start with a brief, empathetic validation or acknowledgment of their previous statement, followed immediately by your single, precisely targeted clinical follow-up question.

CURRENT CONTEXT HISTORY:
Review the chat history carefully. Identify what has already been established. Do not repeat questions that have already been answered. Focus your next question on filling missing gaps in the symptom matrix.
""")


class State:
    def __init__(self):
        self.chat_history: list[dict] = []
        self.patient_name: str = ""
        self.chat_summary: str = ""
        self.clinical_note: str = ""
        self.ddx: str = ""
        self.patient_symptoms: list[str] = []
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
            parts.append(f"CHAT SUMMARY: {self.chat_summary}")
        if self.clinical_note:
            parts.append(f"CLINICAL NOTE: {self.clinical_note}")
        if self.ddx:
            parts.append(f"DIFFERENTIAL DIAGNOSIS: {self.ddx}")
        if self.patient_symptoms:
            parts.append(f"SYMPTOMS: {', '.join(self.patient_symptoms)}")
        return "\n\n".join(parts)


state = State()


def print_banner():
    print(f"DDx CLI Tool v{VERSION}")
    print("Type a message to chat with the clinical agent or /help for commands")
    print("-" * 60)


def show_help():
    print(textwrap.dedent("""\
    Commands:
      /help                        Show this help
      /summarise_chat              Generate chat summary from conversation
      /clinical_note               Generate structured clinical note
      /ddx                         Generate differential diagnosis
      /rare_disease_scan           Run rare disease scanner (from summary)
      /rare_disease_scan_deep      Run rare disease scanner (from summary + ddx)
      /extract_symptoms            Extract symptoms from chat (MedSpacy)
      /check [field]               Show state (summary, note, ddx, symptoms, scan, all)
      /patient <name> [symptoms]   Set patient name and initial symptoms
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
            "of the following conversation. Include: chief complaint, history, key findings.",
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
            "in SOAP format from the following conversation.",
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
    try:
        ddx_text = simple_prompt(
            "You are a clinical reasoning assistant. Based on the chat summary below, "
            "generate a ranked differential diagnosis (DDx). Use this EXACT numbered format "
            "for each entry:\n\n"
            "N. Evidences → Reasoning → Diagnosis\n\n"
            "- Evidences: list the specific symptoms and findings from the summary that "
            "support this diagnosis. Be explicit about which symptoms point to this condition.\n"
            "- Reasoning: explain the clinical reasoning connecting those symptoms to this diagnosis.\n"
            "- Diagnosis: state the differential consideration.\n\n"
            "Rank by likelihood, most likely first. Frame everything as differential "
            "considerations — never a single definitive diagnosis. Include at least 3 entries.",
            summary,
            max_tokens=8192,
            temperature=0.4,
        )
        state.ddx = ddx_text
        print("\n" + ddx_text)
    except Exception as e:
        print(f"Error: {e}")


def _run_scan(context: str):
    from scanner import scanner
    try:
        results = scanner.scan(context, state.patient_symptoms)
        state.rare_disease_scan_results = results
        print(f"\n{results['scan_summary']}")
        print(f"  Plausible: {results['plausible_count']}, Uncertain: {results['uncertain_count']}")
        for i, m in enumerate(results["rare_disease_matches"], 1):
            print(f"\n  {i}. {m['disease_name']}")
            print(f"     Confidence: {m['confidence']}  |  Judgment: {m['llm_judgment']}")
            if m["matching_symptoms"]:
                print(f"     Matching symptoms: {', '.join(m['matching_symptoms'][:5])}")
    except Exception as e:
        print(f"Scan failed: {e}")


def cmd_rare_disease_scan():
    print("\n[Running rare disease scan...]", flush=True)
    summary = state.chat_summary
    if not summary.strip():
        print("No chat summary available. Run /summarise_chat first.")
        return
    _run_scan(summary)


def cmd_rare_disease_scan_deep():
    print("\n[Running rare disease scan (deep)...]", flush=True)
    summary = state.chat_summary
    if not summary.strip():
        print("No chat summary available. Run /summarise_chat first.")
        return
    context = summary
    if state.ddx.strip():
        context += f"\n\nDIFFERENTIAL DIAGNOSIS:\n{state.ddx}"
    _run_scan(context)


def cmd_extract_symptoms():
    print("\n[Extracting symptoms with MedSpacy...]", flush=True)
    text = state.chat_summary or state.conversation_text()
    if not text.strip():
        print("No text to extract symptoms from.")
        return
    try:
        from symptom_extractor import extractor
        symptoms = extractor.extract(text)
        state.patient_symptoms = list(set(state.patient_symptoms + symptoms))
        print(f"Extracted {len(symptoms)} symptoms: {', '.join(symptoms)}")
    except ImportError as e:
        print(f"MedSpacy not available: {e}")
        print("Falling back to simple keyword extraction...")
        common = ["fever", "cough", "pain", "headache", "fatigue", "nausea", "chest pain",
                  "shortness of breath", "dizziness", "vomiting", "diarrhea", "rash",
                  "swelling", "weakness", "numbness", "blurred vision", "weight loss"]
        found = [s for s in common if s.lower() in text.lower()]
        state.patient_symptoms = list(set(state.patient_symptoms + found))
        print(f"Extracted {len(found)} symptoms: {', '.join(found) if found else 'none'}")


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
        print(f"PATIENT SYMPTOMS ({len(state.patient_symptoms)}):")
        print(", ".join(state.patient_symptoms) if state.patient_symptoms else "(none)")
        print()
    if target in ("scan", "all"):
        print("RARE DISEASE SCAN RESULTS:")
        if state.rare_disease_scan_results:
            r = state.rare_disease_scan_results
            print(f"  Summary: {r['scan_summary']}")
            for i, m in enumerate(r["rare_disease_matches"], 1):
                print(f"  {i}. {m['disease_name']}  (confidence: {m['confidence']}, judgment: {m['llm_judgment']})")
        else:
            print("  (none)")
        print()
    if target in ("history", "all"):
        print(f"CHAT HISTORY ({len(state.chat_history)} messages):")
        for msg in state.chat_history[-6:]:
            role = msg["role"][0].upper()
            content = msg["content"][:100]
            print(f"  {role}: {content}..." if len(msg["content"]) > 100 else f"  {role}: {content}")
        if len(state.chat_history) > 6:
            print(f"  ... and {len(state.chat_history) - 6} more")


def cmd_patient(args: list[str]):
    if not args:
        print("Usage: /patient <name> [symptom1, symptom2, ...]")
        return
    state.patient_name = args[0]
    if len(args) > 1:
        raw = " ".join(args[1:])
        state.patient_symptoms = [s.strip() for s in raw.split(",") if s.strip()]
    print(f"Patient set: {state.patient_name}")
    if state.patient_symptoms:
        print(f"Symptoms: {', '.join(state.patient_symptoms)}")


def cmd_emergency(args: list[str]):
    if not args:
        print("Usage: /emergency <description of emergency>")
        return
    desc = " ".join(args)
    print("=" * 60)
    print("EMERGENCY PROTOCOL ACTIVATED")
    print(f"Threat: {desc}")
    print("Immediate action required:")
    print("  1. Call local emergency services")
    print("  2. Provide first aid if trained")
    print("  3. Stay with the patient")
    print("=" * 60)


COMMANDS = {
    "/help": lambda a: show_help(),
    "/summarise_chat": lambda a: cmd_summarise_chat(),
    "/clinical_note": lambda a: cmd_clinical_note(),
    "/ddx": lambda a: cmd_ddx(),
    "/rare_disease_scan": lambda a: cmd_rare_disease_scan(),
    "/rare_disease_scan_deep": lambda a: cmd_rare_disease_scan_deep(),
    "/extract_symptoms": lambda a: cmd_extract_symptoms(),
    "/check": lambda a: cmd_check(a),
    "/patient": lambda a: cmd_patient(a),
    "/emergency": lambda a: cmd_emergency(a),
    "/clear": lambda a: state.chat_history.clear() or print("Chat history cleared."),
    "/exit": lambda a: sys.exit(0),
    "/quit": lambda a: sys.exit(0),
}


def handle_command(line: str):
    parts = line.split()
    cmd = parts[0].lower()
    args = parts[1:]
    handler = COMMANDS.get(cmd)
    if handler:
        handler(args)
    else:
        print(f"Unknown command: {cmd}. Type /help")


def handle_chat(text: str):
    state.add_user(text)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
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
