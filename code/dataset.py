"""
PyTorch Geometric Dataset for SDD simulation.
Handles graph data loading, splitting, and batching.
"""

import os
import pickle
import numpy as np
import torch
from torch_geometric.data import Data, Dataset, InMemoryDataset
from torch_geometric.loader import DataLoader
from torch_geometric.transforms import NormalizeFeatures
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler
from sklearn.decomposition import PCA
from typing import List, Tuple, Optional, Dict
from pathlib import Path
import networkx as nx

from config import SPLIT_CONFIG, PCA_CONFIG, CACHE_DIR, TRAIN_CONFIG
from feature_extractor import extract_all_features


class SDDDataset(InMemoryDataset):
    """
    SDD Dataset for PyTorch Geometric.
    Stores graph states as PyG Data objects with node features and graph-level labels.
    """
    
    def __init__(self, root: str, states: List = None, 
                 feature_names: List[str] = None,
                 transform=None, pre_transform=None):
        self.states = states
        self.feature_names = feature_names
        super().__init__(root, transform, pre_transform)
        self.data, self.slices = torch.load(self.processed_paths[0])
    
    @property
    def raw_file_names(self):
        return []
    
    @property
    def processed_file_names(self):
        return ['sdd_data.pt']
    
    def download(self):
        pass
    
    def process(self):
        if self.states is None:
            raise ValueError("States must be provided for processing")
        
        data_list = []
        
        for state in self.states:
            # Convert NetworkX graph to PyG Data
            pyg_data = self._nx_to_pyg(state.graph, state.is_deadlock)
            data_list.append(pyg_data)
        
        # Apply pre-transform if provided
        if self.pre_transform is not None:
            data_list = [self.pre_transform(d) for d in data_list]
        
        data, slices = self.collate(data_list)
        torch.save((data, slices), self.processed_paths[0])
    
    def _nx_to_pyg(self, graph: nx.MultiDiGraph, label: bool) -> Data:
        """Convert NetworkX graph to PyTorch Geometric Data object."""
        # Node features: one-hot encoding of node type
        node_types = [d.get("type", "unknown") for _, d in graph.nodes(data=True)]
        unique_types = sorted(set(node_types))
        type_to_idx = {t: i for i, t in enumerate(unique_types)}
        
        x = torch.zeros((len(node_types), len(unique_types)), dtype=torch.float)
        for i, t in enumerate(node_types):
            x[i, type_to_idx[t]] = 1.0
        
        # Edge index
        edge_list = []
        edge_attr_list = []
        edge_types = [d.get("type", "unknown") for _, _, d in graph.edges(data=True)]
        unique_edge_types = sorted(set(edge_types))
        edge_type_to_idx = {t: i for i, t in enumerate(unique_edge_types)}
        
        node_to_idx = {n: i for i, n in enumerate(graph.nodes())}
        
        for u, v, data in graph.edges(data=True):
            edge_list.append([node_to_idx[u], node_to_idx[v]])
            edge_type = data.get("type", "unknown")
            edge_attr = torch.zeros(len(unique_edge_types), dtype=torch.float)
            edge_attr[edge_type_to_idx[edge_type]] = 1.0
            edge_attr_list.append(edge_attr)
        
        edge_index = torch.tensor(edge_list, dtype=torch.long).t().contiguous() if edge_list else torch.empty((2, 0), dtype=torch.long)
        edge_attr = torch.stack(edge_attr_list) if edge_attr_list else torch.empty((0, len(unique_edge_types)), dtype=torch.float)
        
        # Graph-level label
        y = torch.tensor([1.0 if label else 0.0], dtype=torch.float)
        
        # Global features (from feature extractor)
        global_feat, _ = extract_all_features(graph, [], include_rule_features=False)
        global_feat = torch.tensor(global_feat, dtype=torch.float).unsqueeze(0)
        
        return Data(
            x=x,
            edge_index=edge_index,
            edge_attr=edge_attr,
            y=y,
            global_features=global_feat,
            num_nodes=len(node_types),
        )


class SDDFeatureDataset:
    """
    Feature-based dataset for baseline classifiers (RF, SVM, MLP).
    Uses extracted feature vectors instead of raw graphs.
    """
    
    def __init__(self, states: List, feature_names: List[str],
                 include_rule_features: bool = False,
                 pca_transform: Optional[PCA] = None,
                 scaler: Optional[StandardScaler] = None,
                 fit_transformers: bool = True):
        
        self.states = states
        self.feature_names = feature_names
        self.include_rule_features = include_rule_features
        
        # Extract features
        print("Extracting features for dataset...")
        X_list = []
        y_list = []
        
        for state in states:
            vec, _ = extract_all_features(
                state.graph, 
                state.applicable_rules,
                include_rule_features
            )
            X_list.append(vec)
            y_list.append(1.0 if state.is_deadlock else 0.0)
        
        self.X = np.stack(X_list)
        self.y = np.array(y_list)
        
        # Apply scaling
        if scaler is None:
            self.scaler = StandardScaler()
            self.X = self.scaler.fit_transform(self.X)
        else:
            self.scaler = scaler
            self.X = self.scaler.transform(self.X)
        
        # Apply PCA
        if pca_transform is None and PCA_CONFIG.get("enabled", True) and fit_transformers:
            self.pca = PCA(n_components=PCA_CONFIG.get("target_dim", 32))
            self.X = self.pca.fit_transform(self.X)
        elif pca_transform is not None:
            self.pca = pca_transform
            self.X = self.pca.transform(self.X)
        else:
            self.pca = None
    
    def get_split(self, train_ratio: float = 0.7, val_ratio: float = 0.15, 
                  test_ratio: float = 0.15, seed: int = 42,
                  stratify: bool = True) -> Tuple:
        """Split dataset into train/val/test."""
        stratify_y = self.y if stratify else None
        
        # First split: train vs (val + test)
        X_train, X_temp, y_train, y_temp = train_test_split(
            self.X, self.y, 
            train_size=train_ratio,
            random_state=seed,
            stratify=stratify_y
        )
        
        # Second split: val vs test
        val_ratio_adj = val_ratio / (val_ratio + test_ratio)
        stratify_temp = y_temp if stratify else None
        
        X_val, X_test, y_val, y_test = train_test_split(
            X_temp, y_temp,
            train_size=val_ratio_adj,
            random_state=seed,
            stratify=stratify_temp
        )
        
        return (X_train, y_train), (X_val, y_val), (X_test, y_test)
    
    def get_loaders(self, batch_size: int = 64, **split_kwargs) -> Tuple:
        """Get PyTorch DataLoaders for train/val/test."""
        (X_train, y_train), (X_val, y_val), (X_test, y_test) = self.get_split(**split_kwargs)
        
        train_dataset = torch.utils.data.TensorDataset(
            torch.FloatTensor(X_train), torch.FloatTensor(y_train)
        )
        val_dataset = torch.utils.data.TensorDataset(
            torch.FloatTensor(X_val), torch.FloatTensor(y_val)
        )
        test_dataset = torch.utils.data.TensorDataset(
            torch.FloatTensor(X_test), torch.FloatTensor(y_test)
        )
        
        train_loader = DataLoader(train_dataset, batch_size=batch_size, shuffle=True)
        val_loader = DataLoader(val_dataset, batch_size=batch_size, shuffle=False)
        test_loader = DataLoader(test_dataset, batch_size=batch_size, shuffle=False)
        
        return train_loader, val_loader, test_loader


def create_datasets(states: List, feature_names: List[str],
                    include_rule_features: bool = False) -> Tuple:
    """
    Create both graph and feature datasets with consistent splits.
    Returns:
        - graph_dataset: SDDDataset for GNN
        - feature_dataset: SDDFeatureDataset for baselines
        - splits: train/val/test indices
    """
    # Use fixed seed for reproducibility
    seed = SPLIT_CONFIG.get("seed", 42)
    
    # Create feature dataset (handles splitting)
    feature_dataset = SDDFeatureDataset(
        states, feature_names,
        include_rule_features=include_rule_features,
        fit_transformers=True
    )
    
    # Get splits
    (X_train, y_train), (X_val, y_val), (X_test, y_test) = feature_dataset.get_split(
        train_ratio=SPLIT_CONFIG["train_ratio"],
        val_ratio=SPLIT_CONFIG["val_ratio"],
        test_ratio=SPLIT_CONFIG["test_ratio"],
        seed=seed,
        stratify=SPLIT_CONFIG["stratify"]
    )
    
    # Get indices for consistent graph dataset splitting
    n_total = len(states)
    indices = np.arange(n_total)
    
    from sklearn.model_selection import train_test_split
    stratify_y = np.array([1 if s.is_deadlock else 0 for s in states]) if SPLIT_CONFIG["stratify"] else None
    
    train_idx, temp_idx = train_test_split(indices, train_size=SPLIT_CONFIG["train_ratio"], 
                                            random_state=seed, stratify=stratify_y)
    val_ratio_adj = SPLIT_CONFIG["val_ratio"] / (SPLIT_CONFIG["val_ratio"] + SPLIT_CONFIG["test_ratio"])
    stratify_temp = stratify_y[temp_idx] if stratify_y is not None else None
    val_idx, test_idx = train_test_split(temp_idx, train_size=val_ratio_adj,
                                          random_state=seed, stratify=stratify_temp)
    
    # Create graph datasets for each split
    train_states = [states[i] for i in train_idx]
    val_states = [states[i] for i in val_idx]
    test_states = [states[i] for i in test_idx]
    
    graph_train = SDDDataset(root=str(CACHE_DIR / "graph_train"), states=train_states, feature_names=feature_names)
    graph_val = SDDDataset(root=str(CACHE_DIR / "graph_val"), states=val_states, feature_names=feature_names)
    graph_test = SDDDataset(root=str(CACHE_DIR / "graph_test"), states=test_states, feature_names=feature_names)
    
    return {
        "graph_train": graph_train,
        "graph_val": graph_val,
        "graph_test": graph_test,
        "feature_train": (X_train, y_train),
        "feature_val": (X_val, y_val),
        "feature_test": (X_test, y_test),
        "feature_dataset": feature_dataset,
        "scaler": feature_dataset.scaler,
        "pca": feature_dataset.pca,
        "train_idx": train_idx,
        "val_idx": val_idx,
        "test_idx": test_idx,
    }


if __name__ == "__main__":
    # Quick test
    from groove_parser import GROOVEState
    
    # Create dummy states
    G = nx.MultiDiGraph()
    G.add_node("p1", type="Process")
    G.add_node("f1", type="Fork")
    G.add_edge("p1", "f1", type="holds")
    
    states = [
        GROOVEState(G, "test_0", 0, False, ["get-left"]),
        GROOVEState(G, "test_1", 1, True, []),
    ]
    
    vec, names = extract_all_features(G, [])
    print(f"Feature vector: {vec.shape}")
    
    dataset = SDDFeatureDataset(states, names)
    print(f"Dataset X: {dataset.X.shape}, y: {dataset.y.shape}")
    
    (X_tr, y_tr), (X_val, y_val), (X_te, y_te) = dataset.get_split()
    print(f"Train: {X_tr.shape}, Val: {X_val.shape}, Test: {X_te.shape}")