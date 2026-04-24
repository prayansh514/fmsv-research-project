# LLM-Guided Decision Heuristics for SAT-Based ATPG

**Course:** CS525 - Formal Methods in Systems Verification  
**Supervisor:** Professor Chandan Karfa  

### Research Team:
* **Ritvij Gopal** (Roll No: 230101085)
* **Pratyush Kumar Swain** (Roll No: 230101079)
* **Prayansh Kumar** (Roll No: 230101081)
* **Parv Goyal** (Roll No: 230101124)

---

## 📌 Project Overview
Traditional Automatic Test Pattern Generation (ATPG) relies on mathematically rigorous but exhaustively slow symbolic algorithms (like CDCL-based SAT solvers) to find test patterns for stuck-at faults. This project introduces a **Unified Neuro-Symbolic ATPG Approach**. By integrating a Large Language Model (Google Gemini 2.5 Flash) with a formal SAT solver (Glucose3), the system uses topological pattern recognition to predict sensitization paths, safely pruning the exponential search space. 

On complex benchmarks (e.g., c432), this hybrid guidance achieved up to a **99% reduction in solver decisions** while maintaining formal equivalence.

---

## 🛠️ The Role of Yosys
To evaluate realistic silicon geometry rather than generic logic strings, this framework relies heavily on **Yosys Open SYnthesis Suite** for frontend parsing and netlist generation. 

Yosys is used to convert abstract RTL (`.v` files) into an internal graph representation that our Python engine can parse. We utilize two distinct synthesis flows:
1. **Generic Logic Synthesis (`abc -g simple`):** Maps the circuit to fundamental logic primitives (`$_AND_`, `$_NOT_`, `$_NOR_`) to establish algorithmic baseline proofs.
2. **Technology-Mapped Synthesis (`abc -liberty`):** Maps the netlist explicitly to the **Nangate 45nm Standard Cell Library**, successfully processing complex industrial gates (e.g., `AOI221_X1`, `OAI33_X1`) to prove the viability of LLM reasoning on physical hardware layouts.

---

## 🚀 Phased Implementation

### Step 1: Baseline SAT-ATPG in Berkeley ABC
Before introducing AI heuristics, we established a ground-truth formal solver natively in C++.
* Implemented a custom `atpg` command directly inside **Berkeley ABC**.
* Converted Logic Networks into And-Inverter Graphs (AIGs) to build miter circuits (Good vs. Faulty).
* Leveraged ABC's internal **MiniSAT** engine to derive test vectors and extract baseline telemetry (Decisions, Conflicts, Learned Clauses, and LBD values).
* Achieved 100% fault coverage on small-scale ISCAS-85 benchmarks (c17) and identified mathematically redundant faults.

### Step 2: Neuro-Symbolic Guidance System (PySAT + Gemini)
We decoupled the solver into Python using **PySAT (Glucose3)** and integrated the **Gemini 2.5 Flash** API to act as a heuristic navigator.
* **Topology Translation:** The parsed Yosys JSON netlist is converted into explicit Boolean equations representing the fault's logic cone (fan-in and fan-out).
* **Strategic Prompting:** The LLM is queried to analyze the bottleneck gates and predict **Assumptions**—specific side-inputs that must be held to non-controlling values to allow fault observation.
* **Search Space Pruning:** These logical hints are injected directly into Glucose3, bypassing the solver's native (and often inefficient) VSIDS branching heuristics.

### Step 3: Closed-Loop Feedback & Refinement
Because LLMs are prone to hallucinating mathematically invalid logic, we engineered an autonomous safety and refinement wrapper.
* **UNSAT Core Extraction:** If the LLM's assumptions logically contradict the circuit physics (causing a False UNSAT), the solver mathematically pinpoints the failure using an `UNSAT CORE`.
* **The Refinement Prompt:** The framework feeds this mathematical proof of failure back to the LLM, forcing it to analyze its mistake and generate a safe, refined set of assumptions.
* **Global Memory:** A persistent knowledge base tracks hallucinations across different wire tests, preventing the model from repeating topological errors during the run.

---

## 📊 Key Results
* **Small-Scale (c17):** LLM sensitization hints reduced native solver decisions by **71%** (from 7 decisions down to 2).
* **Large-Scale (c432):** For deep convergent logic cones (e.g., Wire 211 SA0), the baseline solver required 202 decisions and 26 conflicts. The LLM-guided flow solved the exact same fault in **2 decisions and 0 conflicts**—a **99% reduction in computational overhead**.

---

## 💻 How to Run
1. Install requirements:
   ```bash
   pip install google-genai python-sat
