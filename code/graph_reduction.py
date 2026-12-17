"""
Graph reduction operations for SDD simulation.
Implements the preprocessing steps from Table 3 of the paper:
- Backward reachability (remove unreachable subgraphs)
- Isomorphism elimination (canonical labeling + duplicate removal)
- Node/edge pruning (remove irrelevant elements)
"""

import networkx as nx
from typing import List, Set, Dict, Tuple, Optional
import hashlib
from collections import Counter
import pickle
from pathlib import Path
from tqdm import tqdm

from config import CACHE_DIR, REDUCTION_OPS


def backward_reachability_pruning(graph: nx.MultiDiGraph, 
                                   target_node_types: List[str] = None) -> nx.MultiDiGraph:
    """
    Remove nodes/edges not reachable from target nodes (e.g., deadlock-indicating nodes).
    In deadlock detection, we care about wait-for cycles, so we preserve nodes
    involved in potential circular waits.
    """
    if target_node_types is None:
        target_node_types = ["Process", "Resource", "Lock", "Philosopher", "Fork"]
    
    # Find target nodes
    target_nodes = set()
    for n, attrs in graph.nodes(data=True):
        node_type = attrs.get("type", "")
        if any(t.lower() in node_type.lower() for t in target_node_types):
            target_nodes.add(n)
    
    if not target_nodes:
        return graph
    
    # Backward reachability: find all nodes that can reach target nodes
    # In a directed graph, we reverse edges and do forward reachability
    reversed_graph = graph.reverse(copy=True)
    reachable = set()
    
    for target in target_nodes:
        reachable.update(nx.single_source_shortest_path_length(reversed_graph, target).keys())
    
    # Also include target nodes themselves
    reachable.update(target_nodes)
    
    # Create subgraph with only reachable nodes
    subgraph = graph.subgraph(reachable).copy()
    return subgraph


def remove_isomorphic_duplicates(graphs: List[nx.MultiDiGraph]) -> List[nx.MultiDiGraph]:
    """
    Remove isomorphic duplicate graphs using canonical labeling.
    Uses Weisfeiler-Lehman graph hashing for fast approximate isomorphism detection,
    followed by exact VF2 check for collisions.
    """
    from networkx.algorithms.graph_hashing import weisfeiler_lehman_graph_hash
    
    # First pass: WL hashing
    hash_to_graphs = {}
    for g in graphs:
        try:
            h = weisfeiler_lehman_graph_hash(g, node_attr="type", edge_attr="type", iterations=3)
        except:
            # Fallback for graphs without type attributes
            h = weisfeiler_lehman_graph_hash(g, iterations=3)
        
        if h not in hash_to_graphs:
            hash_to_graphs[h] = []
        hash_to_graphs[h].append(g)
    
    # Second pass: exact isomorphism check within hash buckets
    unique_graphs = []
    for bucket in hash_to_graphs.values():
        if len(bucket) == 1:
            unique_graphs.append(bucket[0])
        else:
            # Exact pairwise isomorphism check
            for g in bucket:
                is_duplicate = False
                for u in unique_graphs:
                    if nx.is_isomorphic(g, u, 
                                        node_match=lambda n1, n2: n1.get("type") == n2.get("type"),
                                        edge_match=lambda e1, e2: e1.get("type") == e2.get("type")):
                        is_duplicate = True
                        break
                if not is_duplicate:
                    unique_graphs.append(g)
    
    return unique_graphs


def canonical_label(graph: nx.MultiDiGraph) -> nx.MultiDiGraph:
    """
    Apply canonical labeling to a graph for consistent node ordering.
    Uses NetworkX's canonical labeling (based on bliss/nauty if available).
    """
    try:
        # Use NetworkX's canonical form
        from networkx.algorithms.isomorphism import canonical_form
        return canonical_form(graph, node_attr="type", edge_attr="type")
    except:
        # Fallback: relabel nodes by degree + type
        nodes = list(graph.nodes(data=True))
        nodes.sort(key=lambda x: (x[1].get("type", ""), graph.degree(x[0])))
        mapping = {old: i for i, (old, _) in enumerate(nodes)}
        return nx.relabel_nodes(graph, mapping, copy=True)


def graph_reduction_pipeline(graph: nx.MultiDiGraph, 
                              config: Dict = None) -> nx.MultiDiGraph:
    """
    Full graph reduction pipeline from the paper (Table 3):
    1. Remove unreachable subgraphs (backward reachability)
    2. Remove isomorphic duplicates (handled at dataset level)
    3. Canonical labeling
    """
    if config is None:
        config = REDUCTION_OPS
    
    g = graph.copy()
    
    if config.get("remove_unreachable", True):
        g = backward_reachability_pruning(g)
    
    if config.get("canonical_label", True):
        g = canonical_label(g)
    
    return g


def reduce_dataset_graphs(graphs: List[nx.MultiDiGraph], 
                           config: Dict = None) -> List[nx.MultiDiGraph]:
    """Apply reduction pipeline to a list of graphs, then deduplicate."""
    if config is None:
        config = REDUCTION_OPS
    
    print(f"Reducing {len(graphs)} graphs...")
    
    # Apply pipeline to each graph
    reduced = []
    for g in tqdm(graphs, desc="Graph reduction"):
        reduced.append(graph_reduction_pipeline(g, config))
    
    # Remove isomorphic duplicates
    if config.get("remove_isomorphic", True):
        print("Removing isomorphic duplicates...")
        reduced = remove_isomorphic_duplicates(reduced)
    
    print(f"Reduced to {len(reduced)} unique graphs")
    return reduced


def extract_wait_for_graph(graph: nx.MultiDiGraph) -> nx.DiGraph:
    """
    Extract the wait-for graph from a system state graph.
    Wait-for edges: Process A waits for Process B if A holds a resource B needs.
    """
    wfg = nx.DiGraph()
    
    # Find all processes and resources
    processes = {n for n, d in graph.nodes(data=True) 
                 if "process" in d.get("type", "").lower() or "philosopher" in d.get("type", "").lower()}
    resources = {n for n, d in graph.nodes(data=True) 
                 if "resource" in d.get("type", "").lower() or "fork" in d.get("type", "").lower() or "lock" in d.get("type", "").lower()}
    
    # Build wait-for edges
    for p in processes:
        # Resources held by this process
        held = set()
        for _, tgt, data in graph.out_edges(p, data=True):
            if data.get("type") in ["holds", "hasLock", "hasLeft", "hasRight"]:
                held.add(tgt)
        
        # Resources this process is waiting for
        waiting_for = set()
        for _, tgt, data in graph.out_edges(p, data=True):
            if data.get("type") in ["waits", "waitsFor", "requests"]:
                waiting_for.add(tgt)
        
        # Other processes holding resources we wait for
        for r in waiting_for:
            for other_p in processes:
                if other_p != p:
                    for _, tgt2, data in graph.out_edges(other_p, data=True):
                        if tgt2 == r and data.get("type") in ["holds", "hasLock"]:
                            wfg.add_edge(p, other_p)
    
    return wfg


def has_deadlock_cycle(graph: nx.MultiDiGraph) -> bool:
    """Check if graph has a wait-for cycle (deadlock indicator)."""
    wfg = extract_wait_for_graph(graph)
    try:
        return len(list(nx.simple_cycles(wfg))) > 0
    except:
        return False


def count_deadlock_indicators(graph: nx.MultiDiGraph) -> Dict[str, int]:
    """Count various deadlock indicators in a graph."""
    wfg = extract_wait_for_graph(graph)
    
    indicators = {
        "wait_for_cycles": 0,
        "max_cycle_length": 0,
        "processes_in_cycle": 0,
        "resources_in_cycle": 0,
    }
    
    try:
        cycles = list(nx.simple_cycles(wfg))
        indicators["wait_for_cycles"] = len(cycles)
        if cycles:
            indicators["max_cycle_length"] = max(len(c) for c in cycles)
            # Count unique processes in cycles
            proc_in_cycles = set()
            for c in cycles:
                proc_in_cycles.update(c)
            indicators["processes_in_cycle"] = len(proc_in_cycles)
    except:
        pass
    
    return indicators


if __name__ == "__main__":
    # Test with a simple graph
    G = nx.MultiDiGraph()
    G.add_node("p1", type="Process")
    G.add_node("p2", type="Process")
    G.add_node("f1", type="Fork")
    G.add_node("f2", type="Fork")
    G.add_edge("p1", "f1", type="holds")
    G.add_edge("p2", "f2", type="holds")
    G.add_edge("p1", "f2", type="waits")
    G.add_edge("p2", "f1", type="waits")
    
    print("Original graph:", G.number_of_nodes(), "nodes", G.number_of_edges(), "edges")
    
    wfg = extract_wait_for_graph(G)
    print("Wait-for graph edges:", list(wfg.edges()))
    print("Has deadlock cycle:", has_deadlock_cycle(G))
    print("Indicators:", count_deadlock_indicators(G))
    
    reduced = graph_reduction_pipeline(G)
    print("Reduced graph:", reduced.number_of_nodes(), "nodes")