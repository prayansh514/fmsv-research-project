#--author -Prayansh Kumar
# technology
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
        self.solver = Glucose3()
        self.vars = {}
        self.next_id = 1
        self.gates = []
        self.aliases = []
        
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
        
        # 1. FIX: Intelligently find the Top Module (ignore the empty blackbox modules)
        top_module = None
        for m_name, m_data in data['modules'].items():
            if m_data.get('attributes', {}).get('top', 0) == 1:
                top_module = m_name
                break
        if not top_module:
            # Fallback: Pick the module with the highest number of gates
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
            
            # 2. FIX: Handle Nangate 45nm specific pin names (A1, A2, Z, ZN)
            ports = cell_data['connections']
            
            pin_a = ports.get('A', ports.get('A1', [None]))[0]
            raw_a = str(pin_a) if pin_a is not None else None
            
            pin_b = ports.get('B', ports.get('A2', [None]))[0]
            raw_b = str(pin_b) if pin_b is not None else None
            
            pin_y = ports.get('Y', ports.get('Z', ports.get('ZN', [None])))[0]
            raw_y = str(pin_y) if pin_y is not None else None
            
            # Skip complex sequential gates (like Flip-Flops) if they sneak in
            if not raw_a or not raw_y: continue 
            
            A = bit_to_name.get(raw_a, raw_a)
            B = bit_to_name.get(raw_b, raw_b) if raw_b else None
            Y = bit_to_name.get(raw_y, raw_y)
            
            self.gates.append((core_type, A, B, Y))
            self.all_wires.extend([w for w in [A, B, Y] if w and w not in self.all_wires])
            
        self.all_wires = list(set(self.all_wires))

    def add_gate_clauses(self, gtype, a_name, b_name, y_name, sfx=""):
        A, Y = self.get_id(a_name, sfx), self.get_id(y_name, sfx)
        
        # --- UPDATED CNF MATH FOR TECH LIBRARY GATES ---
        if gtype == "NOT":
            self.solver.add_clause([-A, -Y])
            self.solver.add_clause([A, Y])
            return
        elif gtype == "BUF":
            self.solver.add_clause([-A, Y])
            self.solver.add_clause([A, -Y])
            return

        B = self.get_id(b_name, sfx)
        if gtype == "AND":
            self.solver.add_clause([-A, -B, Y])
            self.solver.add_clause([A, -Y])
            self.solver.add_clause([B, -Y])
        elif gtype == "OR":
            self.solver.add_clause([A, B, -Y])
            self.solver.add_clause([-A, Y])
            self.solver.add_clause([-B, Y])
        elif gtype == "NAND":
            self.solver.add_clause([-A, -B, -Y])
            self.solver.add_clause([A, Y])
            self.solver.add_clause([B, Y])
        elif gtype == "NOR":
            self.solver.add_clause([A, B, Y])
            self.solver.add_clause([-A, -Y])
            self.solver.add_clause([-B, -Y])
        elif gtype == "XOR":
            self.solver.add_clause([-Y, A, B])
            self.solver.add_clause([-Y, -A, -B])
            self.solver.add_clause([Y, -A, B])
            self.solver.add_clause([Y, A, -B])
        elif gtype == "XNOR":
            self.solver.add_clause([-Y, -A, B])
            self.solver.add_clause([-Y, A, -B])
            self.solver.add_clause([Y, A, B])
            self.solver.add_clause([Y, -A, -B])
        # -----------------------------------------------

    def get_real_llm_assumptions(self, fault_wire, stuck_at):
        """REQUIREMENT: Justifiable LLM Flow interacting with real Gemini."""
        print(f"  🤖 [LLM Agent] Asking Gemini 2.5 Flash for sensitization hints...")
        
        prompt = f"""
        You are a hardware verification expert. I am running SAT-based ATPG.
        I am testing a Stuck-At-{stuck_at} fault on wire '{fault_wire}'.
        Here is the gate-level netlist topology:
        {self.gates}
        
        To sensitize the path from '{fault_wire}' to any output, which side-inputs should be held to non-controlling values?
        Respond strictly with a JSON dictionary mapping wire names to integers (0 or 1). Do not include any other text.
        Example format: {{"N2": 0, "N6": 1}}
        """
        
        
        try:
            response = client.models.generate_content(
                model='gemini-2.5-flash',
                contents=prompt,
            )
            clean_text = re.sub(r'```json|```', '', response.text).strip()
            hints = json.loads(clean_text)
            print(f"  🤖 [LLM Agent] Received Hints: {hints}")
            return hints
        except Exception as e:
            print(f"  ⚠️ [LLM Agent] API Check Failed (Error: {e}). Defaulting to pure SAT.")
            return {}

    def run_atpg(self, fault_wire, stuck_at, use_llm=False):
        mode_str = "LLM-GUIDED" if use_llm else "BASELINE"
        print(f"\n[{mode_str}] Testing '{fault_wire}' Stuck-At-{stuck_at}")
        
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

        assumptions = []
        if use_llm:
            hints = self.get_real_llm_assumptions(fault_wire, stuck_at)
            for var_name, val in hints.items():
                if var_name in self.all_wires:
                    var_id = self.get_id(var_name, "_good")
                    assumptions.append(var_id if val == 1 else -var_id)

        start_time = time.time()
        result = self.solver.solve(assumptions=assumptions)
        solve_time = time.time() - start_time
        
        stats = self.solver.accum_stats()
        decisions = stats.get('decisions', 0)
        
        print(f"  -> Solve Time: {solve_time:.6f}s | Decisions: {decisions} | Conflicts: {stats.get('conflicts', 0)}")
        
        if result:
            model = self.solver.get_model()
            pattern = {inp: (1 if self.get_id(inp, "_good") in model else 0) for inp in self.inputs}
            print(f"  -> Test Pattern: {pattern}")
        else:
            print("  -> Result: UNSAT (Undetectable Fault)")
            
        return decisions, solve_time

if __name__ == "__main__":
    target_file = sys.argv[1] if len(sys.argv) > 1 else "c17.json"
    print(f"=== Starting Automated ATPG Flow for {target_file} ===")
    
    init_engine = AutoATPG()
    init_engine.parse_json_netlist(target_file)
    wires_to_test = init_engine.all_wires
    
    print(f"Found {len(wires_to_test)} total wires to test.\n")
    
    for i, wire in enumerate(wires_to_test):
        for stuck_val in [0, 1]:
            print("-" * 60)
            base_engine = AutoATPG()
            base_engine.parse_json_netlist(target_file)
            base_decisions, base_time = base_engine.run_atpg(wire, stuck_val, use_llm=False)
            
            # Test LLM on just the first 3 faults to respect free tier limits
            if i < 3: 
                time.sleep(2) 
                llm_engine = AutoATPG()
                llm_engine.parse_json_netlist(target_file)
                llm_decisions, llm_time = llm_engine.run_atpg(wire, stuck_val, use_llm=True)
                
                print(f"\n  [COMPARISON] Decisions: {base_decisions} (Base) vs {llm_decisions} (LLM)")
                if llm_decisions < base_decisions:
                    print("  🏆 SUCCESS: LLM Guidance successfully pruned the SAT search space!")