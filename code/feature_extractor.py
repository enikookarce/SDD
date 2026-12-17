"""
Feature extraction for SDD simulation.
Extracts structural features from graph states for GNN input and baseline classifiers.
Matches the feature set described in the paper (Section 4).
"""

import networkx as nx
import numpy as np
from typing import List, Dict, Tuple, Optional, Any
from collections import Counter
import pickle
from pathlib import Path
from tqdm import tqdm

from config import FEATURE_CONFIG, RAW_FEATURE_DIM, CACHE_DIR
from graph_reduction import extract_wait_for_graph, has_deadlock_cycle, count_deadlock_indicators


def extract_structural_features(graph: nx.MultiDiGraph) -> Dict[str, float]:
    """Extract basic structural statistics from a graph."""
    features = {}
    
    n_nodes = graph.number_of_nodes()
    n_edges = graph.number_of_edges()
    
    features["node_count"] = float(n_nodes)
    features["edge_count"] = float(n_edges)
    features["density"] = float(n_edges / (n_nodes * (n_nodes - 1))) if n_nodes > 1 else 0.0
    
    # Degree statistics
    degrees = [d for _, d in graph.degree()]
    if degrees:
        features["avg_degree"] = float(np.mean(degrees))
        features["max_degree"] = float(np.max(degrees))
        features["min_degree"] = float(np.min(degrees))
        features["degree_std"] = float(np.std(degrees))
        # Degree entropy
        deg_counts = Counter(degrees)
        total = sum(deg_counts.values())
        features["degree_entropy"] = float(-sum((c/total) * np.log2(c/total) for c in deg_counts.values()))
    else:
        features["avg_degree"] = features["max_degree"] = features["min_degree"] = 0.0
        features["degree_std"] = features["degree_entropy"] = 0.0
    
    # Connected components
    undirected = graph.to_undirected()
    components = list(nx.connected_components(undirected))
    features["num_components"] = float(len(components))
    if components:
        largest_cc = max(len(c) for c in components)
        features["largest_component_ratio"] = float(largest_cc / n_nodes)
    else:
        features["largest_component_ratio"] = 0.0
    
    return features


def extract_cycle_features(graph: nx.MultiDiGraph) -> Dict[str, float]:
    """Extract cycle-related features (critical for deadlock detection)."""
    features = {}
    
    # Wait-for graph cycles (most important)
    indicators = count_deadlock_indicators(graph)
    features["has_wait_for_cycle"] = float(1.0 if indicators["wait_for_cycles"] > 0 else 0.0)
    features["wait_for_cycle_count"] = float(indicators["wait_for_cycles"])
    features["max_wait_for_cycle_length"] = float(indicators["max_cycle_length"])
    features["processes_in_deadlock_cycle"] = float(indicators["processes_in_cycle"])
    
    # Simple cycles in undirected graph (structural)
    undirected = graph.to_undirected()
    try:
        cycles = list(nx.simple_cycles(undirected.to_directed()))
        features["num_simple_cycles"] = float(len(cycles))
        if cycles:
            features["max_cycle_length"] = float(max(len(c) for c in cycles))
            features["avg_cycle_length"] = float(np.mean([len(c) for c in cycles]))
        else:
            features["max_cycle_length"] = features["avg_cycle_length"] = 0.0
    except:
        features["num_simple_cycles"] = features["max_cycle_length"] = features["avg_cycle_length"] = 0.0
    
    # Cycle basis (fundamental cycles)
    try:
        if nx.is_connected(undirected):
            cycle_basis = nx.cycle_basis(undirected)
            features["cycle_basis_size"] = float(len(cycle_basis))
            if cycle_basis:
                features["avg_cycle_basis_length"] = float(np.mean([len(c) for c in cycle_basis]))
            else:
                features["avg_cycle_basis_length"] = 0.0
        else:
            features["cycle_basis_size"] = features["avg_cycle_basis_length"] = 0.0
    except:
        features["cycle_basis_size"] = features["avg_cycle_basis_length"] = 0.0
    
    return features


def extract_scc_features(graph: nx.MultiDiGraph) -> Dict[str, float]:
    """Extract strongly connected component features."""
    features = {}
    
    try:
        sccs = list(nx.strongly_connected_components(graph))
        features["num_scc"] = float(len(sccs))
        
        if sccs:
            scc_sizes = [len(scc) for scc in sccs]
            features["largest_scc_size"] = float(max(scc_sizes))
            features["avg_scc_size"] = float(np.mean(scc_sizes))
            
            # SCC size entropy
            total = sum(scc_sizes)
            features["scc_size_entropy"] = float(-sum((s/total) * np.log2(s/total) for s in scc_sizes))
            
            # Number of non-trivial SCCs (size > 1)
            features["nontrivial_scc_count"] = float(sum(1 for s in scc_sizes if s > 1))
        else:
            features["largest_scc_size"] = features["avg_scc_size"] = 0.0
            features["scc_size_entropy"] = features["nontrivial_scc_count"] = 0.0
    except:
        features["num_scc"] = features["largest_scc_size"] = features["avg_scc_size"] = 0.0
        features["scc_size_entropy"] = features["nontrivial_scc_count"] = 0.0
    
    return features


def extract_type_distribution_features(graph: nx.MultiDiGraph) -> Dict[str, float]:
    """Extract node/edge type distribution features."""
    features = {}
    
    # Node types
    node_types = [d.get("type", "unknown") for _, d in graph.nodes(data=True)]
    type_counts = Counter(node_types)
    total_nodes = sum(type_counts.values())
    
    if total_nodes > 0:
        features["num_node_types"] = float(len(type_counts))
        features["node_type_entropy"] = float(-sum((c/total_nodes) * np.log2(c/total_nodes) for c in type_counts.values()))
        
        # Specific type ratios
        for t in ["Process", "Resource", "Lock", "Fork", "Philosopher", "Message", "Buffer"]:
            features[f"node_type_ratio_{t.lower()}"] = float(type_counts.get(t, 0) / total_nodes)
    else:
        features["num_node_types"] = features["node_type_entropy"] = 0.0
    
    # Edge types
    edge_types = [d.get("type", "unknown") for _, _, d in graph.edges(data=True)]
    edge_type_counts = Counter(edge_types)
    total_edges = sum(edge_type_counts.values())
    
    if total_edges > 0:
        features["num_edge_types"] = float(len(edge_type_counts))
        features["edge_type_entropy"] = float(-sum((c/total_edges) * np.log2(c/total_edges) for c in edge_type_counts.values()))
        
        for t in ["holds", "waits", "waitsFor", "requests", "releases", "sends", "receives", "locks", "unlocks"]:
            features[f"edge_type_ratio_{t.lower()}"] = float(edge_type_counts.get(t, 0) / total_edges)
    else:
        features["num_edge_types"] = features["edge_type_entropy"] = 0.0
    
    return features


def extract_rule_applicability_features(graph: nx.MultiDiGraph, 
                                         rule_names: List[str]) -> Dict[str, float]:
    """
    Extract rule applicability features.
    NOTE: In the paper, these are EXCLUDED because they coincide with the label.
    This function is provided for ablation studies (Future Work #2).
    """
    features = {}
    
    # Count applicable rules per type
    rule_categories = {
        "acquire": sum(1 for r in rule_names if "acquire" in r.lower() or "get" in r.lower() or "request" in r.lower()),
        "release": sum(1 for r in rule_names if "release" in r.lower() or "unlock" in r.lower()),
        "internal": sum(1 for r in rule_names if "internal" in r.lower() or "compute" in r.lower()),
        "communication": sum(1 for r in rule_names if "send" in r.lower() or "receive" in r.lower() or "sync" in r.lower()),
    }
    
    for cat, count in rule_categories.items():
        features[f"applicable_rules_{cat}"] = float(count)
    
    features["total_applicable_rules"] = float(len(rule_names))
    features["num_applicable_rules"] = float(len(rule_names))  # alias
    
    return features


def extract_all_features(graph: nx.MultiDiGraph, 
                          applicable_rules: List[str] = None,
                          include_rule_features: bool = False) -> np.ndarray:
    """
    Extract complete feature vector for a graph state.
    
    Args:
        graph: NetworkX graph
        applicable_rules: List of applicable rule names
        include_rule_features: Whether to include rule applicability features (EXCLUDED in main paper)
    
    Returns:
        Feature vector as numpy array
    """
    features = {}
    
    # Structural features
    if FEATURE_CONFIG.get("node_count", True):
        features.update(extract_structural_features(graph))
    
    if FEATURE_CONFIG.get("num_cycles", True) or FEATURE_CONFIG.get("has_wait_for_cycle", True):
        features.update(extract_cycle_features(graph))
    
    if FEATURE_CONFIG.get("num_scc", True):
        features.update(extract_scc_features(graph))
    
    if FEATURE_CONFIG.get("node_type_entropy", True) or FEATURE_CONFIG.get("edge_type_entropy", True):
        features.update(extract_type_distribution_features(graph))
    
    # Rule applicability (excluded in main paper, included for ablation)
    if include_rule_features and applicable_rules:
        features.update(extract_rule_applicability_features(graph, applicable_rules))
    elif not include_rule_features and FEATURE_CONFIG.get("applicable_rules_count", False):
        # Just the count if enabled but not full features
        features["total_applicable_rules"] = float(len(applicable_rules) if applicable_rules else 0)
    
    # Convert to sorted array for consistency
    feature_names = sorted(features.keys())
    feature_vector = np.array([features[name] for name in feature_names], dtype=np.float32)
    
    return feature_vector, feature_names


def extract_dataset_features(states: List, 
                              include_rule_features: bool = False) -> Tuple[np.ndarray, List[str]]:
    """Extract features for a list of states."""
    print(f"Extracting features for {len(states)} states...")
    
    feature_vectors = []
    feature_names = None
    
    for state in tqdm(states):
        vec, names = extract_all_features(
            state.graph, 
            state.applicable_rules,
            include_rule_features
        )
        feature_vectors.append(vec)
        if feature_names is None:
            feature_names = names
    
    X = np.stack(feature_vectors)
    print(f"Feature matrix shape: {X.shape}")
    return X, feature_names


if __name__ == "__main__":
    # Test with a simple graph
    G = nx.MultiDiGraph()
    G.add_node("p1", type="Process")
    G.add_node("p2", type="Process")
    G.add_node("f1", type="Fork")
    G.add_edge("p1", "f1", type="holds")
    G.add_edge("p2", "f1", type="waits")
    
    vec, names = extract_all_features(G, applicable_rules=["get-left", "get-right"])
    print(f"Feature vector shape: {vec.shape}")
    print(f"Feature names: {names}")
    print(f"Sample values: {vec[:10]}")