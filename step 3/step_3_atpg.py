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
            top_attr = m_data.get('attributes', {}).get('top', 0)
            if top_attr == 1 or str(top_attr) == "1" or str(top_attr) == "00000000000000000000000000000001":
                top_module = m_name
                break
        
        if not top_module:
            valid_modules = {k: v for k, v in data['modules'].items() if v.get('cells')}
            if valid_modules:
                top_module = max(valid_modules.keys(), key=lambda k: len(valid_modules[k].get('cells', {})))
            else:
                top_module = max(data['modules'].keys(), key=lambda k: len(data['modules'][k].get('cells', {})))
            
        module_data = data['modules'][top_module]
        
        bit_to_name = {}
        if 'netnames' in module_data:
            for net_name, net_data in module_data['netnames'].items():
                if net_data.get('hide_name', 0) == 0:  
                    for bit in net_data['bits']:
                        bit_to_name[str(bit)] = net_name
        
        for port_name, port_data in module_data['ports'].items():
            if port_data['direction'] == 'input':
                self.inputs.append(port_name)
            elif port_data['direction'] == 'output':
                self.outputs.append(port_name)
                
        for cell_name, cell_data in module_data.get('cells', {}).items():
            gtype = cell_data['type']
            
            if "AOI221" in gtype: core_type = "AOI221"
            elif "OAI22" in gtype: core_type = "OAI22"
            elif "OAI33" in gtype: core_type = "OAI33"
            elif "AOI21" in gtype: core_type = "AOI21"
            elif "OAI21" in gtype: core_type = "OAI21"
            elif "NAND" in gtype: core_type = "NAND"
            elif "NOR" in gtype: core_type = "NOR"
            elif "XNOR" in gtype: core_type = "XNOR"
            elif "XOR" in gtype: core_type = "XOR"
            elif "AND" in gtype: core_type = "AND"
            elif "OR" in gtype: core_type = "OR"
            elif "NOT" in gtype or "INV" in gtype: core_type = "NOT"
            elif "BUF" in gtype: core_type = "BUF"
            else: 
                print(f"  [Warning] Skipping unsupported or sequential cell type: {gtype}")
                continue
            
            ports = cell_data['connections']
            
            raw_y = None
            for out_name in ['Y', 'Z', 'ZN', 'Q', 'QN', 'S', 'CO']:
                if out_name in ports and ports[out_name]:
                    raw_y = str(ports[out_name][0])
                    break
            
            if not raw_y: continue 
            
            raw_inputs = []
            if core_type == "AOI221":
                for p in ['A', 'B1', 'B2', 'C1', 'C2']:
                    raw_inputs.append(str(ports.get(p, [None])[0]))
            elif core_type == "OAI22":
                for p in ['A1', 'A2', 'B1', 'B2']:
                    raw_inputs.append(str(ports.get(p, [None])[0]))
            elif core_type == "OAI33":
                for p in ['A1', 'A2', 'A3', 'B1', 'B2', 'B3']:
                    raw_inputs.append(str(ports.get(p, [None])[0]))
            elif core_type in ["AOI21", "OAI21"]:
                for p in ['A', 'B1', 'B2']:
                    raw_inputs.append(str(ports.get(p, [None])[0]))
            else:
                for p_name, p_bits in ports.items():
                    if p_name not in ['Y', 'Z', 'ZN', 'Q', 'QN', 'S', 'CO']:
                        if p_bits and p_bits[0] is not None:
                            raw_inputs.append(str(p_bits[0]))
                            
            if not raw_inputs or 'None' in raw_inputs: continue
            
            Y = bit_to_name.get(raw_y, raw_y)
            inputs = [bit_to_name.get(ri, ri) for ri in raw_inputs]
            
            self.gates.append((core_type, inputs, Y))
            self.all_wires.extend(inputs + [Y])
            
        self.all_wires = list(set(self.all_wires))

    def add_gate_clauses(self, gtype, inputs, y_name, sfx=""):
        Y = self.get_id(y_name, sfx)
        ins = [self.get_id(i, sfx) for i in inputs]
        
        if gtype == "NOT":
            self.solver.add_clause([-ins[0], -Y]); self.solver.add_clause([ins[0], Y]); return
        elif gtype == "BUF":
            self.solver.add_clause([-ins[0], Y]); self.solver.add_clause([ins[0], -Y]); return

        if gtype == "AND":
            self.solver.add_clause([-i for i in ins] + [Y])
            for i in ins: self.solver.add_clause([i, -Y])
        elif gtype == "OR":
            self.solver.add_clause([i for i in ins] + [-Y])
            for i in ins: self.solver.add_clause([-i, Y])
        elif gtype == "NAND":
            self.solver.add_clause([-i for i in ins] + [-Y])
            for i in ins: self.solver.add_clause([i, Y])
        elif gtype == "NOR":
            self.solver.add_clause([i for i in ins] + [Y])
            for i in ins: self.solver.add_clause([-i, -Y])
        elif gtype == "XOR":
            A, B = ins[0], ins[1]
            self.solver.add_clause([-Y, A, B]); self.solver.add_clause([-Y, -A, -B])
            self.solver.add_clause([Y, -A, B]); self.solver.add_clause([Y, A, -B])
        elif gtype == "XNOR":
            A, B = ins[0], ins[1]
            self.solver.add_clause([-Y, -A, B]); self.solver.add_clause([-Y, A, -B])
            self.solver.add_clause([Y, A, B]); self.solver.add_clause([Y, -A, -B])
        elif gtype == "AOI21":
            A, B1, B2 = ins[0], ins[1], ins[2]
            self.solver.add_clause([-Y, -A])
            self.solver.add_clause([-Y, -B1, -B2])
            self.solver.add_clause([Y, A, B1])
            self.solver.add_clause([Y, A, B2])
        elif gtype == "OAI21":
            A, B1, B2 = ins[0], ins[1], ins[2]
            self.solver.add_clause([Y, A])
            self.solver.add_clause([Y, B1, B2])
            self.solver.add_clause([-Y, -A, -B1])
            self.solver.add_clause([-Y, -A, -B2])
        elif gtype == "AOI221":
            A, B1, B2, C1, C2 = ins[0], ins[1], ins[2], ins[3], ins[4]
            self.solver.add_clause([-Y, -A])
            self.solver.add_clause([-Y, -B1, -B2])
            self.solver.add_clause([-Y, -C1, -C2])
            self.solver.add_clause([Y, A, B1, C1])
            self.solver.add_clause([Y, A, B1, C2])
            self.solver.add_clause([Y, A, B2, C1])
            self.solver.add_clause([Y, A, B2, C2])
        elif gtype == "OAI22":
            A1, A2, B1, B2 = ins[0], ins[1], ins[2], ins[3]
            self.solver.add_clause([Y, A1, A2])
            self.solver.add_clause([Y, B1, B2])
            for a in [A1, A2]:
                for b in [B1, B2]:
                    self.solver.add_clause([-Y, -a, -b])
        elif gtype == "OAI33":
            A1, A2, A3, B1, B2, B3 = ins[0], ins[1], ins[2], ins[3], ins[4], ins[5]
            self.solver.add_clause([Y, A1, A2, A3])
            self.solver.add_clause([Y, B1, B2, B3])
            for a in [A1, A2, A3]:
                for b in [B1, B2, B3]:
                    self.solver.add_clause([-Y, -a, -b])

    def _equations_text(self):
        equations = []
        for gtype, inputs, y in self.gates:
            in_str = " ".join([f"(Wire {i})" for i in inputs])
            equations.append(f"Wire {y} = {gtype} {in_str}")
        return "\n".join(equations)

    def _format_history(self, global_history):
        if not global_history: return ""
        recent = global_history[-3:]
        return f"\nGLOBAL KNOWLEDGE BASE (PAST MISTAKES):\nIn previous tests on this exact circuit, you made these hallucinated guesses which crashed the solver:\n{json.dumps(recent, indent=2)}\nDO NOT repeat these topological errors.\n"

    def get_llm_guiding_clauses(self, fault_wire, global_history=[]):
        print(f"  🧠 [Step 2] Translating circuit to equations and predicting clauses for {fault_wire}...")
        
        prompt = f"""
        You are a hardware verification expert guiding a SAT solver.
        Here is the circuit topology represented as Boolean logic equations:
        {self._equations_text()}
        {self._format_history(global_history)}
        
        Target Fault Wire: '{fault_wire}'
        
        STEP 1: Identify the gates that directly drive '{fault_wire}' (fan-in) and the gates driven by '{fault_wire}' (fan-out).
        STEP 2: Based strictly on the truth tables of those specific neighboring gates, suggest exactly 2 true boolean lemmas (conflict clauses) that the SAT solver can use to skip impossible states.
        
        Format STRICTLY as a JSON list of lists containing wire names. Use "NOT " for negated wires.
        Example format: [["NOT N1", "N2"], ["N3", "NOT N4"]]
        DO NOT output any other text. NO markdown formatting. NO conversational introduction. ONLY the raw brackets.
        """
        return self._call_llm_and_parse(prompt)

    def refine_llm_guiding_clauses(self, fault_wire, previous_clauses, exact_conflicts, global_history=[]):
        print(f"  🔄 [Step 3] Closed-Loop Feedback: Asking LLM to refine clauses...")
        
        readable_conflicts = []
        for conflict in exact_conflicts[:5]: 
            clause_names = []
            for lit in conflict:
                for name, var_id in self.vars.items():
                    if var_id == abs(lit):
                        prefix = "NOT " if lit < 0 else ""
                        clause_names.append(prefix + name.replace("_good", ""))
            if clause_names:
                readable_conflicts.append(clause_names)

        prompt = f"""
        You are a hardware verification expert guiding a SAT solver.
        Target Fault Wire: '{fault_wire}'
        Circuit Equations:
        {self._equations_text()}
        {self._format_history(global_history)}
        
        Previously, you suggested these lemmas: {previous_clauses}
        These either broke the formal logic (caused an invalid UNSAT) or failed to improve the solver's search decisions.
        
        The formal SAT solver learned the following exact mathematical conflict clauses during its run:
        {readable_conflicts}
        
        Based on this feedback, suggest exactly 2 NEW, different true boolean lemmas (conflict clauses) that will safely prune the search tree.
        
        Format STRICTLY as a JSON list of lists containing wire names. Use "NOT " for negated wires.
        Example format: [["NOT N1", "N2"], ["N3", "NOT N4"]]
        DO NOT output any other text. NO markdown formatting. NO conversational introduction. ONLY the raw brackets.
        """
        return self._call_llm_and_parse(prompt)

    def _call_llm_and_parse(self, prompt):
        translated_clauses = []
        raw_llm_output = []
        try:
            response = client.models.generate_content(
                model='gemini-2.5-flash',
                contents=prompt,
            )
            clean_text = response.text.replace('```json', '').replace('```', '').strip()
            
            start_idx = clean_text.find('[')
            end_idx = clean_text.rfind(']') + 1
            if start_idx != -1 and end_idx != -1:
                clean_text = clean_text[start_idx:end_idx]
                
            raw_llm_output = ast.literal_eval(clean_text)
            print(f"  🤖 [LLM Prediction]: {raw_llm_output}")
            
            for clause in raw_llm_output:
                current_clause = []
                for lit in clause:
                    is_not = lit.startswith("NOT ")
                    wire_name = lit.replace("NOT ", "").replace("Wire ", "").replace("Wire_", "").strip()
                    
                    if wire_name in self.all_wires:
                        var_id = self.get_id(wire_name, "_good")
                        current_clause.append(-var_id if is_not else var_id)
                    else:
                        print(f"    [Warning] Ignored hallucinated wire name: {wire_name}")
                        
                if current_clause:
                    translated_clauses.append(current_clause)
                    
            return translated_clauses, raw_llm_output
        except Exception as e:
            print(f"  ⚠️ [LLM Agent] Prediction failed (Error: {e}). Defaulting to pure SAT.")
            return [], []

    def run_atpg(self, fault_wire, stuck_at, run_mode="BASELINE", feedback_data=None, global_history=[]):
        print(f"\n[{run_mode}] Testing '{fault_wire}' Stuck-At-{stuck_at}")
        
        for gtype, inputs, y in self.gates:
            self.add_gate_clauses(gtype, inputs, y, sfx="_good")
            if y != fault_wire:
                self.add_gate_clauses(gtype, inputs, y, sfx="_bad")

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

        predicted_clauses_int = []
        raw_llm_prediction = []
        
        if "LLM-GUIDED" in run_mode:
            predicted_clauses_int, raw_llm_prediction = self.get_llm_guiding_clauses(fault_wire, global_history)
        elif "LLM-REFINED" in run_mode and feedback_data:
            predicted_clauses_int, raw_llm_prediction = self.refine_llm_guiding_clauses(
                fault_wire, feedback_data['prev_clauses'], feedback_data['learned_conflicts'], global_history
            )

        for clause in predicted_clauses_int:
            self.solver.add_clause(clause)

        start_time = time.time()
        result = self.solver.solve()
        solve_time = time.time() - start_time
        
        stats = self.solver.accum_stats()
        decisions = stats.get('decisions', 0)
        
        print(f"  -> Solve Time: {solve_time:.6f}s | Decisions: {decisions} | Conflicts: {stats.get('conflicts', 0)}")
        
        proof = self.solver.get_proof()
        learned_clauses = []
        if proof:
            for step in proof:
                if isinstance(step, str) and not step.startswith('d'):
                    lits = [int(x) for x in step.split()[:-1]]
                    if lits:
                        learned_clauses.append(lits)
        
        if run_mode == "BASELINE":
            print(f"  -> Exact Conflict Clauses Learned: {len(learned_clauses)} total.")
        
        if result:
            model = self.solver.get_model()
            pattern = {inp: (1 if self.get_id(inp, "_good") in model else 0) for inp in self.inputs}
            print(f"  -> Test Pattern: {pattern}")
        else:
            print("  -> Result: UNSAT (Undetectable Fault or Invalid Clauses)")
            
        return decisions, result, raw_llm_prediction, learned_clauses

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
    
    global_ai_mistakes = [] 
    
    for i, wire in enumerate(wires_to_test):
        for stuck_val in [0, 1]:
            print("=" * 70)
            
            base_engine = AutoATPG()
            base_engine.parse_json_netlist(target_file)
            base_decisions, base_result, _, base_learned = base_engine.run_atpg(wire, stuck_val, run_mode="BASELINE")
            
            if i < 3:
                time.sleep(2)
                
                llm_engine = AutoATPG()
                llm_engine.parse_json_netlist(target_file)
                curr_decisions, curr_result, curr_pred, curr_learned = llm_engine.run_atpg(wire, stuck_val, run_mode="LLM-GUIDED (Step 2)", global_history=global_ai_mistakes)
                
                retries = 0
                MAX_RETRIES = 5
                
                while retries < MAX_RETRIES:
                    if curr_result == base_result and curr_decisions < base_decisions:
                        break
                        
                    if curr_result == base_result and curr_decisions >= base_decisions:
                        if retries >= 1: 
                            break
                        reason = "No Decision Improvement"
                    else:
                        reason = "Hallucinated Invalid Logic (False UNSAT)"
                        if curr_pred:
                            global_ai_mistakes.append({
                                'fault': f"{wire} S@{stuck_val}",
                                'bad_clauses': curr_pred
                            })
                            print(f"  📝 [Global Memory Updated] Recorded invalid hallucination.")
                            
                    print(f"\n  ⚠️ Triggering Feedback Loop: {reason} (Attempt {retries+1}/{MAX_RETRIES})")
                    time.sleep(2)
                    
                    feedback = {
                        'prev_clauses': curr_pred,
                        'learned_conflicts': curr_learned
                    }
                    
                    refine_engine = AutoATPG()
                    refine_engine.parse_json_netlist(target_file)
                    curr_decisions, curr_result, curr_pred, curr_learned = refine_engine.run_atpg(wire, stuck_val, run_mode=f"LLM-REFINED (Attempt {retries+1})", feedback_data=feedback, global_history=global_ai_mistakes)
                    
                    retries += 1
                
                print(f"\n  [FINAL COMPARISON] Decisions: {base_decisions} (Base) vs {curr_decisions} (Final LLM)")
                if curr_result != base_result:
                    print(f"  ❌ FATAL: LLM could not resolve logic hallucination after {MAX_RETRIES} attempts.")
                elif curr_decisions < base_decisions:
                    print("  🏆 SUCCESS: LLM optimized the search space safely!")
                else:
                    print("  ⚖️ NEUTRAL: Solver found the mathematically correct result, but decision count did not improve.")