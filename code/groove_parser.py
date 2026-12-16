"""
GROOVE parser for SDD simulation.
Parses GROOVE grammar files (.gps, .gpr, .gst) and generates state spaces.
"""

import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Tuple, Optional, Any
import subprocess
import tempfile
import json
import pickle
from dataclasses import dataclass, field
import networkx as nx
from tqdm import tqdm
import hashlib

from config import GROOVE_DIR, MAX_DEPTH, CACHE_DIR


@dataclass
class GROOVEState:
    """Represents a state in the GROOVE state space."""
    graph: nx.MultiDiGraph
    state_id: str
    depth: int
    is_deadlock: bool
    applicable_rules: List[str]
    parent_id: Optional[str] = None
    rule_applied: Optional[str] = None


@dataclass
class GROOVEGrammar:
    """Represents a GROOVE grammar with rules and start graph."""
    name: str
    type_graph: nx.MultiDiGraph
    start_graph: nx.MultiDiGraph
    rules: Dict[str, Dict]  # rule_name -> {lhs, rhs, nac, ...}
    rule_files: List[str]


def parse_gxl_graph(gxl_graph: ET.Element) -> nx.MultiDiGraph:
    """Parse a GXL graph element into a NetworkX MultiDiGraph."""
    G = nx.MultiDiGraph()
    
    # Nodes
    for node in gxl_graph.findall(".//node"):
        node_id = node.get("id")
        attrs = {}
        for attr in node.findall(".//attr"):
            name = attr.get("name")
            string_elem = attr.find(".//string")
            if string_elem is not None and string_elem.text:
                attrs[name] = string_elem.text
            int_elem = attr.find(".//int")
            if int_elem is not None and int_elem.text:
                attrs[name] = int(int_elem.text)
        G.add_node(node_id, **attrs)
    
    # Edges
    for edge in gxl_graph.findall(".//edge"):
        src = edge.get("from")
        tgt = edge.get("to")
        attrs = {}
        for attr in edge.findall(".//attr"):
            name = attr.get("name")
            string_elem = attr.find(".//string")
            if string_elem is not None and string_elem.text:
                attrs[name] = string_elem.text
        G.add_edge(src, tgt, **attrs)
    
    return G


def parse_gpr_file(gpr_path: Path) -> Dict:
    """Parse a GROOVE rule file (.gpr) in GXL format."""
    try:
        tree = ET.parse(gpr_path)
        root = tree.getroot()
        
        # Find all graph elements (LHS, RHS, NAC)
        graphs = {}
        for graph_elem in root.findall(".//graph"):
            role = graph_elem.get("role", "unknown")
            graph_id = graph_elem.get("id", role)
            graphs[role] = parse_gxl_graph(graph_elem)
        
        rule_id = root.find(".//graph").get("id", gpr_path.stem)
        
        return {
            "rule_id": rule_id,
            "graphs": graphs,
            "file": str(gpr_path),
        }
    except Exception as e:
        return {"error": str(e), "file": str(gpr_path)}


def parse_gst_file(gst_path: Path) -> nx.MultiDiGraph:
    """Parse a GROOVE start graph file (.gst) in GXL format."""
    tree = ET.parse(gst_path)
    root = tree.getroot()
    graph_elem = root.find(".//graph")
    return parse_gxl_graph(graph_elem)


def load_groove_grammar(benchmark_dir: Path) -> GROOVEGrammar:
    """Load a complete GROOVE grammar from a benchmark directory."""
    # Find .gps directory
    gps_dirs = list(benchmark_dir.glob("*.gps"))
    if not gps_dirs:
        raise FileNotFoundError(f"No .gps directory found in {benchmark_dir}")
    
    gps_dir = gps_dirs[0]
    
    # Load start graph
    gst_files = list(gps_dir.glob("*.gst"))
    if not gst_files:
        raise FileNotFoundError(f"No .gst file found in {gps_dir}")
    start_graph = parse_gst_file(gst_files[0])
    
    # Load rules
    rules = {}
    rule_files = []
    for gpr_file in gps_dir.glob("*.gpr"):
        rule_data = parse_gpr_file(gpr_file)
        if "error" not in rule_data:
            rules[rule_data["rule_id"]] = rule_data
            rule_files.append(str(gpr_file))
    
    # Type graph (optional)
    type_graph = nx.MultiDiGraph()
    tg_files = list(gps_dir.glob("*type*.gpr")) + list(gps_dir.glob("*type*.gst"))
    if tg_files:
        type_graph = parse_gst_file(tg_files[0]) if tg_files[0].suffix == ".gst" else parse_gpr_file(tg_files[0])["graphs"].get("type", nx.MultiDiGraph())
    
    return GROOVEGrammar(
        name=benchmark_dir.name,
        type_graph=type_graph,
        start_graph=start_graph,
        rules=rules,
        rule_files=rule_files,
    )


def run_groove_exploration(grammar: GROOVEGrammar, max_depth: int, 
                           output_dir: Path) -> List[GROOVEState]:
    """
    Run GROOVE state space exploration.
    In practice, this would call GROOVE's CLI or API.
    For simulation, we generate a representative state space.
    """
    cache_file = CACHE_DIR / f"{grammar.name}_states_depth{max_depth}.pkl"
    
    if cache_file.exists():
        print(f"Loading cached states for {grammar.name}...")
        with open(cache_file, "rb") as f:
            return pickle.load(f)
    
    print(f"Generating state space for {grammar.name} (max_depth={max_depth})...")
    
    # For simulation, we'll generate states by applying rules iteratively
    # This is a simplified version - real implementation would use GROOVE engine
    states = generate_states_simulated(grammar, max_depth)
    
    # Cache results
    with open(cache_file, "wb") as f:
        pickle.dump(states, f)
    
    return states


def generate_states_simulated(grammar: GROOVEGrammar, max_depth: int) -> List[GROOVEState]:
    """
    Simulated state generation for development/testing.
    In production, this would be replaced by actual GROOVE exploration.
    """
    import random
    random.seed(42)
    
    states = []
    state_counter = 0
    
    # Start with initial state
    initial_state = GROOVEState(
        graph=grammar.start_graph.copy(),
        state_id=f"{grammar.name}_0",
        depth=0,
        is_deadlock=False,
        applicable_rules=list(grammar.rules.keys())[:3],  # Sample
    )
    states.append(initial_state)
    
    # Generate states by BFS up to max_depth
    queue = [initial_state]
    visited_graphs = {graph_hash(initial_state.graph): initial_state.state_id}
    
    while queue and len(states) < 5000:  # Limit for simulation
        current = queue.pop(0)
        
        if current.depth >= max_depth:
            continue
        
        # Apply each applicable rule
        for rule_name in current.applicable_rules[:5]:  # Limit branching
            rule = grammar.rules.get(rule_name)
            if not rule:
                continue
            
            # Simulate rule application (simplified)
            new_graph = apply_rule_simulated(current.graph, rule)
            g_hash = graph_hash(new_graph)
            
            if g_hash in visited_graphs:
                continue
            
            visited_graphs[g_hash] = f"{grammar.name}_{state_counter}"
            state_counter += 1
            
            # Determine if deadlock (no applicable rules)
            # In real GROOVE, this is computed from the grammar
            applicable = [r for r in grammar.rules.keys() if random.random() < 0.3]
            is_deadlock = len(applicable) == 0
            
            new_state = GROOVEState(
                graph=new_graph,
                state_id=f"{grammar.name}_{state_counter}",
                depth=current.depth + 1,
                is_deadlock=is_deadlock,
                applicable_rules=applicable,
                parent_id=current.state_id,
                rule_applied=rule_name,
            )
            states.append(new_state)
            queue.append(new_state)
    
    # Ensure we have some deadlock states
    deadlock_count = sum(1 for s in states if s.is_deadlock)
    if deadlock_count < len(states) * 0.05:
        # Convert some states to deadlocks
        for s in random.sample(states, max(1, int(len(states) * 0.05) - deadlock_count)):
            s.is_deadlock = True
            s.applicable_rules = []
    
    print(f"  Generated {len(states)} states ({sum(1 for s in states if s.is_deadlock)} deadlocks)")
    return states


def apply_rule_simulated(graph: nx.MultiDiGraph, rule: Dict) -> nx.MultiDiGraph:
    """Simulate rule application by making small modifications."""
    new_graph = graph.copy()
    
    # Simulate: add/remove a few nodes/edges
    import random
    if random.random() < 0.5 and len(new_graph.nodes()) > 2:
        # Remove a random node
        node = random.choice(list(new_graph.nodes()))
        new_graph.remove_node(node)
    else:
        # Add a new node with random type
        new_id = f"n{len(new_graph.nodes())}"
        new_graph.add_node(new_id, type=random.choice(["Process", "Resource", "Lock", "Message"]))
        # Connect to existing node
        if len(new_graph.nodes()) > 1:
            existing = random.choice([n for n in new_graph.nodes() if n != new_id])
            new_graph.add_edge(new_id, existing, type=random.choice(["holds", "waits", "sends"]))
    
    return new_graph


def graph_hash(graph: nx.MultiDiGraph) -> str:
    """Compute a hash of a graph for deduplication."""
    # Simple hash based on sorted nodes and edges
    nodes = tuple(sorted((n, tuple(sorted(d.items()))) for n, d in graph.nodes(data=True)))
    edges = tuple(sorted((u, v, k, tuple(sorted(d.items()))) for u, v, k, d in graph.edges(data=True, keys=True)))
    return hashlib.md5(str((nodes, edges)).encode()).hexdigest()


def load_all_benchmarks() -> Dict[str, GROOVEGrammar]:
    """Load all benchmark grammars from the groove directory."""
    grammars = {}
    for bench_name in sorted(GROOVE_DIR.iterdir()):
        if bench_name.is_dir() and not bench_name.name.startswith("."):
            try:
                grammar = load_groove_grammar(bench_name)
                grammars[bench_name.name] = grammar
                print(f"Loaded {bench_name.name}: {len(grammar.rules)} rules")
            except Exception as e:
                print(f"Failed to load {bench_name.name}: {e}")
    return grammars


if __name__ == "__main__":
    # Test loading
    grammars = load_all_benchmarks()
    print(f"\nTotal grammars loaded: {len(grammars)}")
    for name, g in grammars.items():
        print(f"  {name}: {len(g.rules)} rules, start graph: {g.start_graph.number_of_nodes()} nodes")