#--author -Prayansh Kumar
import ast
import json
import time
import sys
import re
from google import genai
from pysat.solvers import Glucose3

# ==========================================
# 1. API CONFIGURATION
# ==========================================
client = genai.Client(api_key="insert your key")

class AutoATPG:
    def __init__(self):
        # with_proof=True isn't strictly needed for assumptions, but it's safe to keep
        self.solver = Glucose3(with_proof=True)
        self.vars = {}
        self.next_id = 1
        self.gates = []
        self.inputs = []
        self.outputs = []
        self.all_wires = []

    def get_id(self, name, suffix=""):
        key = f"{name}{suffix}"
        if key not in self.vars:
            self.vars[key] = self.next_id
            self.next_id += 1
        return self.vars[key]

    def parse_json_netlist(self, json_path):
        with open(json_path, 'r') as f:
            data = json.load(f)
        
        top_module = None
        for m_name, m_data in data['modules'].items():
            if m_data.get('attributes', {}).get('top', 0) == 1:
                top_module = m_name
                break
        if not top_module:
            top_module = max(data['modules'].keys(), key=lambda k: len(data['modules'][k].get('cells', {})))
            
        module_data = data['modules'][top_module]
        
        bit_to_name = {}
        if 'netnames' in module_data:
            for net_name, net_data in module_data['netnames'].items():
                if net_data['hide_name'] == 0:  
                    for bit in net_data['bits']:
                        bit_to_name[str(bit)] = net_name
        
        for port_name, port_data in module_data['ports'].items():
            if port_data['direction'] == 'input':
                self.inputs.append(port_name)
            elif port_data['direction'] == 'output':
                self.outputs.append(port_name)
                
        for cell_name, cell_data in module_data['cells'].items():
            gtype = cell_data['type']
            
            if "NAND" in gtype: core_type = "NAND"
            elif "NOR" in gtype: core_type = "NOR"
            elif "XNOR" in gtype: core_type = "XNOR"
            elif "XOR" in gtype: core_type = "XOR"
            elif "AND" in gtype: core_type = "AND"
            elif "OR" in gtype: core_type = "OR"
            elif "NOT" in gtype or "INV" in gtype: core_type = "NOT"
            elif "BUF" in gtype: core_type = "BUF"
            else: continue
            
            ports = cell_data['connections']
            pin_a = ports.get('A', ports.get('A1', [None]))[0]
            raw_a = str(pin_a) if pin_a is not None else None
            
            pin_b = ports.get('B', ports.get('A2', [None]))[0]
            raw_b = str(pin_b) if pin_b is not None else None
            
            pin_y = ports.get('Y', ports.get('Z', ports.get('ZN', [None])))[0]
            raw_y = str(pin_y) if pin_y is not None else None
            
            if not raw_a or not raw_y: continue 
            
            A = bit_to_name.get(raw_a, raw_a)
            B = bit_to_name.get(raw_b, raw_b) if raw_b else None
            Y = bit_to_name.get(raw_y, raw_y)
            
            self.gates.append((core_type, A, B, Y))
            self.all_wires.extend([w for w in [A, B, Y] if w and w not in self.all_wires])
            
        self.all_wires = list(set(self.all_wires))

    def add_gate_clauses(self, gtype, a_name, b_name, y_name, sfx=""):
        A, Y = self.get_id(a_name, sfx), self.get_id(y_name, sfx)
        if gtype == "NOT":
            self.solver.add_clause([-A, -Y]); self.solver.add_clause([A, Y]); return
        elif gtype == "BUF":
            self.solver.add_clause([-A, Y]); self.solver.add_clause([A, -Y]); return

        B = self.get_id(b_name, sfx)
        if gtype == "AND":
            self.solver.add_clause([-A, -B, Y]); self.solver.add_clause([A, -Y]); self.solver.add_clause([B, -Y])
        elif gtype == "OR":
            self.solver.add_clause([A, B, -Y]); self.solver.add_clause([-A, Y]); self.solver.add_clause([-B, Y])
        elif gtype == "NAND":
            self.solver.add_clause([-A, -B, -Y]); self.solver.add_clause([A, Y]); self.solver.add_clause([B, Y])
        elif gtype == "NOR":
            self.solver.add_clause([A, B, Y]); self.solver.add_clause([-A, -Y]); self.solver.add_clause([-B, -Y])
        elif gtype == "XOR":
            self.solver.add_clause([-Y, A, B]); self.solver.add_clause([-Y, -A, -B])
            self.solver.add_clause([Y, -A, B]); self.solver.add_clause([Y, A, -B])
        elif gtype == "XNOR":
            self.solver.add_clause([-Y, -A, B]); self.solver.add_clause([-Y, A, -B])
            self.solver.add_clause([Y, A, B]); self.solver.add_clause([Y, -A, -B])

    def _equations_text(self):
        equations = []
        for gtype, a, b, y in self.gates:
            if b:
                equations.append(f"Wire {y} = (Wire {a}) {gtype} (Wire {b})")
            else:
                equations.append(f"Wire {y} = {gtype} (Wire {a})")
        return "\n".join(equations)

    def _format_history(self, global_history):
        if not global_history: return ""
        recent = global_history[-3:]
        return f"\nGLOBAL KNOWLEDGE BASE (PAST MISTAKES):\nIn previous tests on this exact circuit, you made these hallucinated guesses which crashed the solver:\n{json.dumps(recent, indent=2)}\nDO NOT repeat these topological errors.\n"

    def get_real_llm_assumptions(self, fault_wire, stuck_at, global_history=[]):
        print(f"  🧠 [Step 2] Translating circuit to equations and predicting assumptions for {fault_wire}...")
        
        prompt = f"""
        You are a hardware verification expert guiding a SAT solver.
        Here is the circuit topology represented as Boolean logic equations:
        {self._equations_text()}
        {self._format_history(global_history)}
        
        Target Fault Wire: '{fault_wire}' (Stuck-At-{stuck_at})
        
        To sensitize the path from '{fault_wire}' to any output, which side-inputs should be held to non-controlling values?
        Suggest a few key wire assignments that the SAT solver can use as initial assumptions to skip impossible states.
        
        Format STRICTLY as a JSON dictionary mapping wire names to integers (0 or 1).
        Example format: {{"N2": 0, "N6": 1}}
        DO NOT output any other text. NO markdown formatting. NO conversational introduction. ONLY the raw braces.
        """
        return self._call_llm_and_parse_assumptions(prompt)

    def refine_llm_assumptions(self, fault_wire, stuck_at, previous_hints, unsat_core, global_history=[]):
        print(f"  🔄 [Step 3] Closed-Loop Feedback: Asking LLM to refine assumptions...")
        
        prompt = f"""
        You are a hardware verification expert guiding a SAT solver.
        Target Fault Wire: '{fault_wire}' (Stuck-At-{stuck_at})
        Circuit Equations:
        {self._equations_text()}
        {self._format_history(global_history)}
        
        Previously, you suggested these side-input hints: {previous_hints}
        These either broke the formal logic (caused an invalid UNSAT) or failed to improve the solver's search decisions.
        
        The formal SAT solver returned an UNSAT CORE containing the following variables from your hints that logically contradicted the circuit physics:
        {unsat_core}
        
        Based on this mathematical proof of failure, suggest a NEW, different set of side-input values that will safely prune the search tree.
        
        Format STRICTLY as a JSON dictionary mapping wire names to integers (0 or 1).
        Example format: {{"N2": 0, "N6": 1}}
        DO NOT output any other text. NO markdown formatting. NO conversational introduction. ONLY the raw braces.
        """
        return self._call_llm_and_parse_assumptions(prompt)

    def _call_llm_and_parse_assumptions(self, prompt):
        valid_hints = {}
        raw_llm_output = {}
        try:
            response = client.models.generate_content(
                model='gemini-2.5-flash',
                contents=prompt,
            )
            # Aggressive formatting wipe
            clean_text = response.text.replace('```json', '').replace('```', '').strip()
            
            start_idx = clean_text.find('{')
            end_idx = clean_text.rfind('}') + 1
            if start_idx != -1 and end_idx != -1:
                clean_text = clean_text[start_idx:end_idx]
                
            # Use AST to prevent single quote crashes
            raw_llm_output = ast.literal_eval(clean_text)
            print(f"  🤖 [LLM Prediction]: {raw_llm_output}")
            
            for k, v in raw_llm_output.items():
                wire_name = str(k).replace("Wire ", "").replace("Wire_", "").strip()
                if wire_name in self.all_wires:
                    valid_hints[wire_name] = int(v)
                else:
                    print(f"    [Warning] Ignored hallucinated wire name: {wire_name}")
                    
            return valid_hints, raw_llm_output
        except Exception as e:
            print(f"  ⚠️ [LLM Agent] Prediction failed (Error: {e}). Defaulting to pure SAT.")
            return {}, {}

    def run_atpg(self, fault_wire, stuck_at, run_mode="BASELINE", feedback_data=None, global_history=[]):
        print(f"\n[{run_mode}] Testing '{fault_wire}' Stuck-At-{stuck_at}")
        
        for gtype, a, b, y in self.gates:
            self.add_gate_clauses(gtype, a, b, y, sfx="_good")
            if y != fault_wire:
                self.add_gate_clauses(gtype, a, b, y, sfx="_bad")

        bug_var = self.get_id(fault_wire, "_bad")
        self.solver.add_clause([bug_var if stuck_at == 1 else -bug_var])

        for inp in self.inputs:
            if inp != fault_wire:
                v_g, v_b = self.get_id(inp, "_good"), self.get_id(inp, "_bad")
                self.solver.add_clause([-v_g, v_b])
                self.solver.add_clause([v_g, -v_b])

        diff_vars = []
        for out in self.outputs:
            out_g, out_b = self.get_id(out, "_good"), self.get_id(out, "_bad")
            diff = self.get_id(out, "_diff")
            self.solver.add_clause([-diff, out_g, out_b])
            self.solver.add_clause([-diff, -out_g, -out_b])
            self.solver.add_clause([diff, out_g, -out_b])
            self.solver.add_clause([diff, -out_g, out_b])
            diff_vars.append(diff)
        self.solver.add_clause(diff_vars)

        valid_hints = {}
        raw_llm_prediction = {}
        
        if "LLM-GUIDED" in run_mode:
            valid_hints, raw_llm_prediction = self.get_real_llm_assumptions(fault_wire, stuck_at, global_history)
        elif "LLM-REFINED" in run_mode and feedback_data:
            valid_hints, raw_llm_prediction = self.refine_llm_assumptions(
                fault_wire, stuck_at, feedback_data['prev_hints'], feedback_data['unsat_core'], global_history
            )

        assumptions = []
        for var_name, val in valid_hints.items():
            var_id = self.get_id(var_name, "_good")
            assumptions.append(var_id if val == 1 else -var_id)

        start_time = time.time()
        result = self.solver.solve(assumptions=assumptions)
        solve_time = time.time() - start_time
        
        stats = self.solver.accum_stats()
        decisions = stats.get('decisions', 0)
        
        print(f"  -> Solve Time: {solve_time:.6f}s | Decisions: {decisions} | Conflicts: {stats.get('conflicts', 0)}")
        
        # Extract UNSAT CORE instead of learned clauses
        core_names = []
        if not result and len(assumptions) > 0:
            core = self.solver.get_core()
            if core:
                for c in core:
                    for name, var_id in self.vars.items():
                        if var_id == abs(c):
                            core_names.append(name.replace("_good", ""))
        
        if run_mode == "BASELINE" and not result:
            print("  -> Baseline confirmed fault is Undetectable.")
            
        if result:
            model = self.solver.get_model()
            pattern = {inp: (1 if self.get_id(inp, "_good") in model else 0) for inp in self.inputs}
            print(f"  -> Test Pattern: {pattern}")
        else:
            print(f"  -> Result: UNSAT (Undetectable Fault or Hallucinated Assumptions)")
            if core_names:
                print(f"  -> UNSAT Core Extracted: {core_names}")
            
        return decisions, result, raw_llm_prediction, core_names

# ==========================================
# MAIN EXECUTION LOOP
# ==========================================
if __name__ == "__main__":
    target_file = sys.argv[1] if len(sys.argv) > 1 else "c17.json"
    print(f"=== Starting NEURO-SYMBOLIC ATPG Flow for {target_file} ===")
    
    init_engine = AutoATPG()
    init_engine.parse_json_netlist(target_file)
    wires_to_test = init_engine.all_wires
    
    print(f"Found {len(wires_to_test)} total wires to test.\n")
    
    # ---------------------------------------------------------
    # GLOBAL MEMORY KNOWLEDGE BASE
    # ---------------------------------------------------------
    global_ai_mistakes = [] 
    
    for i, wire in enumerate(wires_to_test):
        for stuck_val in [0, 1]:
            print("=" * 70)
            
            # 1. Run Pure Math Baseline
            base_engine = AutoATPG()
            base_engine.parse_json_netlist(target_file)
            base_decisions, base_result, _, _ = base_engine.run_atpg(wire, stuck_val, run_mode="BASELINE")
            
            # Limit testing to protect quota
            if i < 3:
                time.sleep(2)
                
                # 2. Initial Step 2 LLM Attempt
                llm_engine = AutoATPG()
                llm_engine.parse_json_netlist(target_file)
                curr_decisions, curr_result, curr_pred, curr_core = llm_engine.run_atpg(wire, stuck_val, run_mode="LLM-GUIDED (Step 2)", global_history=global_ai_mistakes)
                
                # ---------------------------------------------------------
                # SMART ITERATIVE WHILE LOOP
                # ---------------------------------------------------------
                retries = 0
                MAX_RETRIES = 5 
                
                while retries < MAX_RETRIES:
                    # Case A: Mathematical Match and Optimized -> Break loop
                    if curr_result == base_result and curr_decisions < base_decisions:
                        break
                        
                    # Case B: Mathematical Match, but NOT optimized
                    if curr_result == base_result and curr_decisions >= base_decisions:
                        if retries >= 1: 
                            break
                        reason = "No Decision Improvement"
                    
                    # Case C: Hallucination (False UNSAT)
                    else:
                        reason = "Hallucinated Invalid Logic (False UNSAT)"
                        # Add hallucination to GLOBAL MEMORY
                        if curr_pred:
                            global_ai_mistakes.append({
                                'fault': f"{wire} S@{stuck_val}",
                                'bad_assumptions': curr_pred,
                                'unsat_core': curr_core
                            })
                            print(f"  📝 [Global Memory Updated] Recorded invalid assumption hallucination.")
                            
                    print(f"\n  ⚠️ Triggering Feedback Loop: {reason} (Attempt {retries+1}/{MAX_RETRIES})")
                    time.sleep(2)
                    
                    feedback = {
                        'prev_hints': curr_pred,
                        'unsat_core': curr_core
                    }
                    
                    refine_engine = AutoATPG()
                    refine_engine.parse_json_netlist(target_file)
                    curr_decisions, curr_result, curr_pred, curr_core = refine_engine.run_atpg(wire, stuck_val, run_mode=f"LLM-REFINED (Attempt {retries+1})", feedback_data=feedback, global_history=global_ai_mistakes)
                    
                    retries += 1
                
                # Final Evaluation Output after the while loop finishes
                print(f"\n  [FINAL COMPARISON] Decisions: {base_decisions} (Base) vs {curr_decisions} (Final LLM)")
                if curr_result != base_result:
                    print(f"  ❌ FATAL: LLM could not resolve logical contradiction after {MAX_RETRIES} attempts.")
                elif curr_decisions < base_decisions:
                    print("  🏆 SUCCESS: LLM optimized the SAT search space safely!")
                else:
                    print("  ⚖️ NEUTRAL: Solver found the mathematically correct result, but decision count did not improve.")