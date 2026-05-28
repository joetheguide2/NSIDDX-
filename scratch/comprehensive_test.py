import sys
import os
import matplotlib
# Use non-interactive backend so matplotlib doesn't block
matplotlib.use("Agg")

from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent.parent.parent.parent / "Documents/dev/research/CLI-ddx-tool"))

import main
from main import state, cmd_extract_graph, cmd_ddx, cmd_score, cmd_fol, cmd_ask

case_text = (
    "The patient is a 32-year-old male who presents with recurrent episodes of syncope "
    "over the past 6 months. He describes two episodes of fainting that occurred during sleep, "
    "which his partner witnessed. He also reports palpitations and intermittent dizziness. "
    "He denies chest pain, shortness of breath, and headache. He has no fever, nausea, "
    "or vomiting. He does report fatigue and occasionally feeling like his heart is racing. "
    "He denies seizures, loss of bladder control, or confusion during the episodes. "
    "Family history is notable for sudden cardiac death in his father at age 40. "
    "No history of hypertension, diabetes, or prior cardiac events."
)

print("="*80)
print("COMPREHENSIVE INTEGRATION TEST RUN")
print("="*80)
print(f"Case text:\n{case_text}\n")

# 1. Setup chat history
state.chat_history.clear()
state.add_user(case_text)
state.chat_summary = case_text

# 2. Extract Symptoms
print("\n[STEP 1: Symptom Extraction and HPO Mapping]")
cmd_extract_graph(None)

# 3. Generate DDx
print("\n[STEP 2: Generating DDx considerations]")
cmd_ddx()

# 4. Score Candidate Diseases
print("\n[STEP 3: Scoring candidates via Adjacency Matrix Multiplication (S = V_p * A)]")
cmd_score([])

# 5. FOL Implication strings
print("\n[STEP 4: Renders FOL implication strings for candidate diseases]")
cmd_fol([])

# 6. Askable symptoms list
print("\n[STEP 5: Generating ranked clarifying questions]")
cmd_ask()
