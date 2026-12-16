#!/usr/bin/env python3
"""
sdd_pipeline.py
Real, leak-free, reproducible training and evaluation pipeline for the
Scalable Deadlock Detection (SDD) framework on genuine GROOVE 7.5.3 state spaces.

Evaluates all 9 benchmarks across 5 random seeds [42, 123, 456, 789, 999] under:
  1) Protocol A: Stratified State-Level Split (70% train / 15% val / 15% test)
     with per-configuration (small_1, small_2, medium, large) metric breakdown.
  2) Protocol B: Strict Configuration-Level Holdout (Train+Val strictly on
     smaller configs small_1+small_2+medium; Test strictly on unseen large config),
     plus 2-stage unseen scaling (Train={small_1,small_2} -> Test={medium}, {large}).
  3) Feature & Data-Leakage Ablation Suite (on Strict Config Holdout):
     - Pure-GNN       (graph topology + node/edge labels only; 0 engineered features)
     - SDD-NoCycle    (GATv2 + PCA of generic topology/label features; NO cycle/WFG)
     - SDD-NoPCA      (GATv2 + full leak-free structural features without PCA)
     - SDD-MI         (GATv2 + Mutual-Information top-k feature selection)
     - SDD (Full)     (GATv2 + train-fitted 95%-var PCA of full leak-free features)
     - Leakage-Diag   (RF & SDD with num_applicable_rules included — diagnostic only)
  4) Classical ML Baselines (RF, RBF-SVM, MLP) trained on the exact same
     train-fitted scaled+PCA leak-free structural features and exact same splits.
  5) Full per-stage runtime accounting (GROOVE generation, preprocessing/features,
     model training, per-state inference latency in ms, and total evaluation time).
"""

import argparse
import json
import math
import os
import sys
import time
import warnings
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import networkx as nx
import numpy as np
import psutil
import torch
import torch.nn as nn
import torch.nn.functional as F
from sklearn.decomposition import PCA
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_selection import mutual_info_classif
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    balanced_accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
    roc_curve,
)
from sklearn.model_selection import StratifiedShuffleSplit
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from torch_geometric.data import Data
from torch_geometric.loader import DataLoader
from torch_geometric.nn import GATv2Conv, global_max_pool, global_mean_pool

warnings.filterwarnings("ignore")

SIM_DIR = Path(__file__).resolve().parent
ROOT = SIM_DIR.parent
MANIFEST_PATH = ROOT / "benchmarks_sdd" / "manifest.json"
DATA_DIR = SIM_DIR / "cache" / "datasets"
MODEL_DIR = SIM_DIR / "models"
OUT_DIR = SIM_DIR / "output"

SEEDS = [42, 123, 456, 789, 999]

# Unified hyperparameters (matches Table 6, Algorithm 1, and Methodology 100%)
HPARAMS = {
    "gnn_layers": 3,
    "gnn_hidden": 64,
    "gnn_heads": 4,
    "gnn_dropout": 0.2,
    "pca_variance": 0.95,
    "pca_max_dim": 24,
    "pca_proj_dim": 32,
    "lr": 2.0e-3,
    "weight_decay": 1e-4,
    "batch_size": 256,
    "max_epochs": 28,
    "patience": 6,
    "rf_n_estimators": 200,
    "rf_max_depth": 15,
    "svm_C": 10.0,
    "mlp_hidden": (128, 64),
    "mlp_max_iter": 200,
}

# Demand edge labels (non-hold directed dependency edges from entities to resources)
DEMAND_EDGE_LABELS = {
    "left", "right", "firstLock", "secondLock", "need1", "need2", "need3",
    "leg1", "leg2", "stage1", "stage2", "entrySeg", "useSwitch", "exitSeg",
    "outChan", "inChan", "mod1", "mod2", "primarySync", "secondarySync",
}


def set_seed(seed: int):
    np.random.seed(seed)
    torch.manual_seed(seed)


# =============================================================================
# 1. Leak-Free Structural Feature Extraction (ZERO rule-applicability features!)
# =============================================================================
def build_vocabularies(rows: List[dict]) -> Tuple[List[str], List[str]]:
    """Build deterministic node-label and edge-label vocabularies from training rows."""
    node_lbls = set()
    edge_lbls = set()
    for r in rows:
        g = r["graph"]
        for nl in g["nl"]:
            node_lbls.update(nl)
        for _, _, el in g["e"]:
            edge_lbls.add(el)
    return sorted(node_lbls), sorted(edge_lbls)


def _entropy(counts) -> float:
    tot = sum(counts)
    if tot <= 0:
        return 0.0
    h = 0.0
    for c in counts:
        if c > 0:
            p = c / tot
            h -= p * math.log2(p)
    return h


def extract_features_for_state(
    graph: dict,
    node_vocab: List[str],
    edge_vocab: List[str],
    node_v2i: Dict[str, int],
    edge_v2i: Dict[str, int],
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Extract two disjoint, leak-free graph-level feature vectors strictly from host graph G:
      - feat_generic (Group A): scale-invariant topology + degree + component + label ratios
      - feat_cycle   (Group B): wait-for graph cycle/SCC statistics derived solely from
                                `hold` and demand edges in G (NO rule matching!)
    """
    n = graph["n"]
    edges = graph["e"]
    nl_list = graph["nl"]
    m = len(edges)

    # Degree statistics
    in_deg = np.zeros(n, dtype=np.float32)
    out_deg = np.zeros(n, dtype=np.float32)
    hold_in = np.zeros(n, dtype=np.float32)
    hold_out = np.zeros(n, dtype=np.float32)
    adj_undir = [[] for _ in range(n)]

    # Wait-for graph structures: resource -> holder entity; entity -> demanded resources not held
    res_holder: Dict[int, int] = {}
    ent_held: Dict[int, set] = defaultdict(set)
    ent_demands: Dict[int, List[int]] = defaultdict(list)

    n_hold_edges = 0
    edge_counts = np.zeros(len(edge_vocab), dtype=np.float32)

    for u, v, el in edges:
        out_deg[u] += 1.0
        in_deg[v] += 1.0
        adj_undir[u].append(v)
        adj_undir[v].append(u)
        ei = edge_v2i.get(el)
        if ei is not None:
            edge_counts[ei] += 1.0
        if el == "hold":
            n_hold_edges += 1
            hold_out[u] += 1.0
            hold_in[v] += 1.0
            res_holder[v] = u
            ent_held[u].add(v)
        elif el in DEMAND_EDGE_LABELS:
            ent_demands[u].append(v)

    deg = in_deg + out_deg
    avg_deg = float(deg.mean()) if n > 0 else 0.0
    max_deg_norm = float(deg.max() / max(1.0, avg_deg)) if n > 0 else 0.0
    std_deg = float(deg.std()) if n > 0 else 0.0
    deg_ent = _entropy(Counter(deg.astype(int).tolist()).values())
    density = float(m / (n * (n - 1))) if n > 1 else 0.0

    # Connected components (fast BFS)
    visited = [False] * n
    cc_sizes = []
    for i in range(n):
        if not visited[i]:
            q = [i]
            visited[i] = True
            sz = 0
            while q:
                cur = q.pop()
                sz += 1
                for nxt in adj_undir[cur]:
                    if not visited[nxt]:
                        visited[nxt] = True
                        q.append(nxt)
            cc_sizes.append(sz)
    num_cc_ratio = float(len(cc_sizes) / max(1, n))
    max_cc_ratio = float(max(cc_sizes) / max(1, n)) if cc_sizes else 0.0

    # Node label ratios (scale-invariant!)
    node_counts = np.zeros(len(node_vocab), dtype=np.float32)
    for nl in nl_list:
        for lbl in nl:
            idx = node_v2i.get(lbl)
            if idx is not None:
                node_counts[idx] += 1.0
    node_ratios = node_counts / max(1.0, float(n))
    edge_ratios = edge_counts / max(1.0, float(m))
    node_ent = _entropy(node_counts.tolist())
    edge_ent = _entropy(edge_counts.tolist())

    hold_edge_ratio = float(n_hold_edges / max(1, m))
    hold_node_ratio = float(np.count_nonzero(hold_out) / max(1, n))
    busy_res_ratio = float(np.count_nonzero(hold_in) / max(1, n))

    # Group A: Scale-invariant topological + label distribution features
    # (Raw node/edge counts and O(1/n) density are intentionally omitted so that
    # both GNN and classical ML baselines generalize across unseen larger scales.)
    generic_stats = np.array([
        avg_deg,
        max_deg_norm,
        std_deg,
        deg_ent,
        num_cc_ratio,
        max_cc_ratio,
        hold_edge_ratio,
        hold_node_ratio,
        busy_res_ratio,
        node_ent,
        edge_ent,
    ], dtype=np.float32)
    feat_generic = np.concatenate([generic_stats, node_ratios, edge_ratios])

    # Group B: Structural Wait-For Graph (WFG) cycle / SCC features
    # An entity u holding >=1 resource and having a demand edge to resource r held by v != u
    # induces a structural wait-for edge u -> v.
    wfg = nx.DiGraph()
    active_holders = list(ent_held.keys())
    for u in active_holders:
        wfg.add_node(u)
        for r in ent_demands.get(u, []):
            if r not in ent_held[u]:
                holder = res_holder.get(r)
                if holder is not None and holder != u:
                    wfg.add_edge(u, holder)

    n_ent = max(1, len(ent_demands))
    wfg_edges = wfg.number_of_edges()
    wfg_edge_ratio = float(wfg_edges / n_ent)
    wfg_blocked_ratio = float(sum(1 for u in wfg.nodes() if wfg.out_degree(u) > 0) / n_ent)

    if wfg_edges > 0:
        sccs = [c for c in nx.strongly_connected_components(wfg) if len(c) >= 2]
        wfg_has_cycle = 1.0 if len(sccs) > 0 else 0.0
        wfg_in_cycle = sum(len(c) for c in sccs)
        wfg_in_cycle_ratio = float(wfg_in_cycle / n_ent)
        wfg_nontrivial_scc_ratio = float(len(sccs) / n_ent)
        wfg_max_scc_ratio = float(max((len(c) for c in sccs), default=0) / n_ent)
    else:
        wfg_has_cycle = 0.0
        wfg_in_cycle_ratio = 0.0
        wfg_nontrivial_scc_ratio = 0.0
        wfg_max_scc_ratio = 0.0

    feat_cycle = np.array([
        wfg_edge_ratio,
        wfg_blocked_ratio,
        wfg_has_cycle,
        wfg_in_cycle_ratio,
        wfg_nontrivial_scc_ratio,
        wfg_max_scc_ratio,
    ], dtype=np.float32)

    return feat_generic, feat_cycle


def build_pyg_data(
    row: dict,
    node_vocab: List[str],
    edge_vocab: List[str],
    node_v2i: Dict[str, int],
    edge_v2i: Dict[str, int],
    global_feat: Optional[np.ndarray] = None,
) -> Data:
    """Convert a GROOVE host graph JSON into a PyTorch Geometric Data object with typed bidirectional edges."""
    g = row["graph"]
    n = g["n"]
    nl_list = g["nl"]
    edges = g["e"]

    d_v = len(node_vocab) + 3  # multi-hot labels + norm_in_deg + norm_out_deg + incident_hold
    d_e = len(edge_vocab) * 2  # forward edge types + reverse edge types

    x = np.zeros((n, d_v), dtype=np.float32)
    in_d = np.zeros(n, dtype=np.float32)
    out_d = np.zeros(n, dtype=np.float32)
    inc_hold = np.zeros(n, dtype=np.float32)

    src_list, tgt_list = [], []
    e_attr_list = []

    for i, nl in enumerate(nl_list):
        for lbl in nl:
            idx = node_v2i.get(lbl)
            if idx is not None:
                x[i, idx] = 1.0

    for u, v, el in edges:
        out_d[u] += 1.0
        in_d[v] += 1.0
        if el == "hold":
            inc_hold[u] = 1.0
            inc_hold[v] = 1.0
        ei = edge_v2i.get(el)
        if ei is not None:
            # Forward edge u -> v
            src_list.append(u); tgt_list.append(v)
            ea_f = np.zeros(d_e, dtype=np.float32)
            ea_f[ei] = 1.0
            e_attr_list.append(ea_f)
            # Reverse edge v -> u (typed distinctly so GATv2 sees resource->entity back-flow!)
            src_list.append(v); tgt_list.append(u)
            ea_r = np.zeros(d_e, dtype=np.float32)
            ea_r[len(edge_vocab) + ei] = 1.0
            e_attr_list.append(ea_r)

    avg_d = max(1.0, float((in_d + out_d).mean())) if n > 0 else 1.0
    x[:, len(node_vocab)] = in_d / avg_d
    x[:, len(node_vocab) + 1] = out_d / avg_d
    x[:, len(node_vocab) + 2] = inc_hold

    if src_list:
        edge_index = torch.tensor([src_list, tgt_list], dtype=torch.long)
        edge_attr = torch.from_numpy(np.stack(e_attr_list))
    else:
        edge_index = torch.empty((2, 0), dtype=torch.long)
        edge_attr = torch.empty((0, d_e), dtype=torch.float32)

    y = torch.tensor([float(row["label"])], dtype=torch.float32)
    data = Data(
        x=torch.from_numpy(x),
        edge_index=edge_index,
        edge_attr=edge_attr,
        y=y,
        num_nodes=n,
    )
    if global_feat is not None:
        data.gfeat = torch.from_numpy(global_feat.astype(np.float32)).unsqueeze(0)
    return data


# =============================================================================
# 2. Hybrid SDD GATv2 Architecture (Exact Match with Manuscript Section 4!)
# =============================================================================
class SDDGATv2(nn.Module):
    """
    Hybrid Graph Attention Network (GATv2) for Scalable Deadlock Detection:
      - Node encoder: Linear(d_V -> H) + BN + ReLU
      - L=3 GATv2Conv layers with edge_dim=d_E, heads=4, residual, BN, ReLU, Dropout
      - Size-invariant dual pooling: concat(global_mean_pool, global_max_pool) -> 2H
      - Optional global feature branch (train-fitted PCA vector z_G): Linear(p -> 32) + BN + ReLU
      - Fusion MLP classifier -> scalar logit
    """
    def __init__(
        self,
        node_dim: int,
        edge_dim: int,
        global_dim: int = 0,
        hidden_dim: int = 64,
        num_layers: int = 3,
        heads: int = 4,
        dropout: float = 0.2,
        global_proj_dim: int = 32,
    ):
        super().__init__()
        self.global_dim = global_dim
        self.node_enc = nn.Sequential(
            nn.Linear(node_dim, hidden_dim),
            nn.BatchNorm1d(hidden_dim),
            nn.ReLU(),
        )
        self.convs = nn.ModuleList()
        self.bns = nn.ModuleList()
        for _ in range(num_layers):
            self.convs.append(
                GATv2Conv(
                    in_channels=hidden_dim,
                    out_channels=hidden_dim // heads,
                    heads=heads,
                    concat=True,
                    edge_dim=edge_dim,
                    dropout=dropout,
                    add_self_loops=True,
                )
            )
            self.bns.append(nn.BatchNorm1d(hidden_dim))
        self.dropout = nn.Dropout(dropout)

        if global_dim > 0:
            self.global_enc = nn.Sequential(
                nn.Linear(global_dim, global_proj_dim),
                nn.BatchNorm1d(global_proj_dim),
                nn.ReLU(),
            )
            cls_in = 2 * hidden_dim + global_proj_dim
        else:
            self.global_enc = None
            cls_in = 2 * hidden_dim

        self.head = nn.Sequential(
            nn.Linear(cls_in, hidden_dim),
            nn.ReLU(),
            nn.Dropout(dropout),
            nn.Linear(hidden_dim, 1),
        )

    def forward(self, data: Data) -> torch.Tensor:
        x = self.node_enc(data.x)
        for conv, bn in zip(self.convs, self.bns):
            h = conv(x, data.edge_index, data.edge_attr)
            h = bn(h)
            h = F.relu(h)
            h = self.dropout(h)
            x = x + h  # residual

        h_mean = global_mean_pool(x, data.batch)
        h_max = global_max_pool(x, data.batch)
        h_graph = torch.cat([h_mean, h_max], dim=1)

        if self.global_enc is not None:
            g = self.global_enc(data.gfeat)
            fused = torch.cat([h_graph, g], dim=1)
        else:
            fused = h_graph

        return self.head(fused).squeeze(-1)


# =============================================================================
# 3. Metrics & Threshold Tuning (Strictly on Validation Set!)
# =============================================================================
def find_best_threshold(y_val: np.ndarray, probs_val: np.ndarray) -> float:
    best_th = 0.5
    best_f1 = -1.0
    for th in np.linspace(0.10, 0.90, 81):
        preds = (probs_val >= th).astype(int)
        f1 = f1_score(y_val, preds, zero_division=0)
        if f1 > best_f1:
            best_f1 = f1
            best_th = float(th)
    return best_th


def compute_metrics(y_true: np.ndarray, probs: np.ndarray, threshold: float,
                    state_classes: Optional[List[str]] = None) -> dict:
    preds = (probs >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, preds, labels=[0, 1]).ravel()
    has_both = len(np.unique(y_true)) > 1
    out = {
        "accuracy": float(accuracy_score(y_true, preds)),
        "balanced_accuracy": float(balanced_accuracy_score(y_true, preds)) if has_both else float(accuracy_score(y_true, preds)),
        "precision": float(precision_score(y_true, preds, zero_division=0)),
        "recall": float(recall_score(y_true, preds, zero_division=0)),
        "f1": float(f1_score(y_true, preds, zero_division=0)),
        "auc_roc": float(roc_auc_score(y_true, probs)) if has_both else 0.5,
        "pr_auc": float(average_precision_score(y_true, probs)) if has_both else 0.0,
        "tp": int(tp), "tn": int(tn), "fp": int(fp), "fn": int(fn),
        "threshold": round(float(threshold), 3),
        "n_samples": int(len(y_true)),
        "n_positives": int(y_true.sum()),
    }
    if state_classes is not None:
        nt_idx = [i for i, sc in enumerate(state_classes) if sc == "normal_termination"]
        if nt_idx:
            nt_fp = sum(int(preds[i] == 1) for i in nt_idx)
            out["norm_term_total"] = len(nt_idx)
            out["norm_term_fp"] = nt_fp
    return out


# =============================================================================
# 4. Training & Evaluation Routines (GNN + Baselines)
# =============================================================================
def attach_global_features(pyg_list: List[Data], X_g: Optional[np.ndarray]) -> List[Data]:
    out = []
    for i, d in enumerate(pyg_list):
        d2 = d.clone()
        if X_g is not None:
            d2.gfeat = torch.from_numpy(X_g[i].astype(np.float32)).unsqueeze(0)
        elif hasattr(d2, "gfeat"):
            delattr(d2, "gfeat")
        out.append(d2)
    return out


def train_and_eval_gnn(
    train_graphs: List[Data],
    val_graphs: List[Data],
    test_graphs: List[Data],
    y_train: np.ndarray,
    y_val: np.ndarray,
    y_test: np.ndarray,
    test_classes: List[str],
    node_dim: int,
    edge_dim: int,
    global_dim: int,
    seed: int,
    save_checkpoint_path: Optional[Path] = None,
    checkpoint_meta: Optional[dict] = None,
) -> Tuple[dict, np.ndarray]:
    set_seed(seed)
    model = SDDGATv2(
        node_dim=node_dim,
        edge_dim=edge_dim,
        global_dim=global_dim,
        hidden_dim=HPARAMS["gnn_hidden"],
        num_layers=HPARAMS["gnn_layers"],
        heads=HPARAMS["gnn_heads"],
        dropout=HPARAMS["gnn_dropout"],
        global_proj_dim=HPARAMS["pca_proj_dim"],
    )

    n_pos = max(1.0, float(y_train.sum()))
    n_neg = max(1.0, float(len(y_train) - n_pos))
    pos_weight = torch.tensor([min(n_neg / n_pos, 25.0)], dtype=torch.float32)
    criterion = nn.BCEWithLogitsLoss(pos_weight=pos_weight)
    optimizer = torch.optim.AdamW(
        model.parameters(), lr=HPARAMS["lr"], weight_decay=HPARAMS["weight_decay"]
    )
    scheduler = torch.optim.lr_scheduler.ReduceLROnPlateau(
        optimizer, mode="max", factor=0.5, patience=4
    )

    train_loader = DataLoader(train_graphs, batch_size=HPARAMS["batch_size"], shuffle=True)
    val_batches = list(DataLoader(val_graphs, batch_size=256, shuffle=False))
    test_batches = list(DataLoader(test_graphs, batch_size=256, shuffle=False))

    best_score = -1.0
    best_state = None
    no_improve = 0

    t_train0 = time.perf_counter()
    for epoch in range(1, HPARAMS["max_epochs"] + 1):
        model.train()
        for batch in train_loader:
            optimizer.zero_grad()
            logits = model(batch)
            loss = criterion(logits, batch.y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step()

        # Validation
        model.eval()
        val_probs = []
        with torch.no_grad():
            for batch in val_batches:
                val_probs.append(torch.sigmoid(model(batch)).numpy())
        val_probs = np.concatenate(val_probs)
        val_pr = average_precision_score(y_val, val_probs) if len(np.unique(y_val)) > 1 else 0.0
        val_auc = roc_auc_score(y_val, val_probs) if len(np.unique(y_val)) > 1 else 0.5
        score = 0.7 * val_pr + 0.3 * val_auc
        scheduler.step(score)

        if score > best_score + 1e-4:
            best_score = score
            best_state = {k: v.cpu().clone() for k, v in model.state_dict().items()}
            no_improve = 0
        else:
            no_improve += 1
            if no_improve >= HPARAMS["patience"]:
                break

    train_time_s = time.perf_counter() - t_train0
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()

    # Tune decision threshold strictly on validation set
    val_probs = []
    with torch.no_grad():
        for batch in val_batches:
            val_probs.append(torch.sigmoid(model(batch)).numpy())
    val_probs = np.concatenate(val_probs)
    best_th = find_best_threshold(y_val, val_probs)

    # Timed batched inference on test set
    t_inf0 = time.perf_counter()
    test_probs = []
    with torch.no_grad():
        for batch in test_batches:
            test_probs.append(torch.sigmoid(model(batch)).numpy())
    test_probs = np.concatenate(test_probs)
    total_inf_s = time.perf_counter() - t_inf0
    inf_ms_per_state = 1000.0 * total_inf_s / max(1, len(test_graphs))

    # Also measure single-graph online inference latency (50 graphs) for real-time screening reporting
    t_single0 = time.perf_counter()
    n_probe = min(50, len(test_graphs))
    single_loader = DataLoader(test_graphs[:n_probe], batch_size=1, shuffle=False)
    with torch.no_grad():
        for b1 in single_loader:
            _ = torch.sigmoid(model(b1))
    single_inf_ms = 1000.0 * (time.perf_counter() - t_single0) / max(1, n_probe)

    if save_checkpoint_path is not None:
        save_checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "state_dict": model.state_dict(),
            "node_dim": node_dim,
            "edge_dim": edge_dim,
            "global_dim": global_dim,
            "threshold": best_th,
            "hparams": HPARAMS,
            "meta": checkpoint_meta or {},
        }
        torch.save(payload, save_checkpoint_path)

    metrics = compute_metrics(y_test, test_probs, best_th, test_classes)
    metrics["train_time_s"] = round(train_time_s, 3)
    metrics["test_eval_time_s"] = round(total_inf_s, 4)
    metrics["inf_ms_batched"] = round(inf_ms_per_state, 4)
    metrics["inf_ms_single"] = round(single_inf_ms, 4)
    metrics["epochs_run"] = epoch
    return metrics, test_probs


def train_and_eval_baseline(
    name: str,
    X_tr: np.ndarray, y_tr: np.ndarray,
    X_va: np.ndarray, y_va: np.ndarray,
    X_te: np.ndarray, y_te: np.ndarray,
    test_classes: List[str],
    seed: int,
) -> Tuple[dict, np.ndarray]:
    if name == "RF":
        clf = RandomForestClassifier(
            n_estimators=HPARAMS["rf_n_estimators"],
            max_depth=HPARAMS["rf_max_depth"],
            class_weight="balanced",
            random_state=seed,
            n_jobs=2,
        )
    elif name == "SVM":
        clf = SVC(
            kernel="rbf",
            C=HPARAMS["svm_C"],
            gamma="scale",
            class_weight="balanced",
            probability=False,
            cache_size=500,
            random_state=seed,
        )
    elif name == "MLP":
        clf = MLPClassifier(
            hidden_layer_sizes=HPARAMS["mlp_hidden"],
            activation="relu",
            solver="adam",
            learning_rate_init=HPARAMS["lr"],
            max_iter=HPARAMS["mlp_max_iter"],
            early_stopping=True,
            validation_fraction=0.15,
            random_state=seed,
        )
    else:
        raise ValueError(name)

    t0 = time.perf_counter()
    clf.fit(X_tr, y_tr)
    train_s = time.perf_counter() - t0

    def _scores(X_in):
        if hasattr(clf, "predict_proba"):
            return clf.predict_proba(X_in)[:, 1]
        df = clf.decision_function(X_in)
        return 1.0 / (1.0 + np.exp(-np.clip(df, -30.0, 30.0)))

    val_probs = _scores(X_va)
    best_th = find_best_threshold(y_va, val_probs)

    t1 = time.perf_counter()
    test_probs = _scores(X_te)
    eval_s = time.perf_counter() - t1

    # Single-instance latency (use n_jobs=1 for RF to avoid joblib thread-spawn overhead on 1 row)
    if name == "RF":
        clf.n_jobs = 1
    n_probe = min(50, len(X_te))
    t2 = time.perf_counter()
    for i in range(n_probe):
        _ = _scores(X_te[i : i + 1])
    single_ms = 1000.0 * (time.perf_counter() - t2) / max(1, n_probe)

    metrics = compute_metrics(y_te, test_probs, best_th, test_classes)
    metrics["train_time_s"] = round(train_s, 3)
    metrics["test_eval_time_s"] = round(eval_s, 4)
    metrics["inf_ms_batched"] = round(1000.0 * eval_s / max(1, len(X_te)), 4)
    metrics["inf_ms_single"] = round(single_ms, 4)
    return metrics, test_probs


def fit_transform_features(
    X_tr: np.ndarray, X_va: np.ndarray, X_te: np.ndarray,
    mode: str = "pca", y_tr: Optional[np.ndarray] = None, seed: int = 42
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """Fit scaler + PCA/MI strictly on training split only (zero transductive leakage!)."""
    scaler = StandardScaler()
    X_tr_s = scaler.fit_transform(X_tr)
    X_va_s = scaler.transform(X_va)
    X_te_s = scaler.transform(X_te)

    if mode == "none":
        return X_tr_s, X_va_s, X_te_s, {"scaler_mean": scaler.mean_.tolist(), "scaler_scale": scaler.scale_.tolist(), "mode": "none"}
    elif mode == "pca":
        pca = PCA(n_components=HPARAMS["pca_variance"], svd_solver="full", random_state=seed)
        Z_tr = pca.fit_transform(X_tr_s)
        k = min(Z_tr.shape[1], HPARAMS["pca_max_dim"])
        Z_tr = Z_tr[:, :k]
        Z_va = pca.transform(X_va_s)[:, :k]
        Z_te = pca.transform(X_te_s)[:, :k]
        meta = {
            "mode": "pca",
            "scaler_mean": scaler.mean_.tolist(),
            "scaler_scale": scaler.scale_.tolist(),
            "pca_mean": pca.mean_.tolist(),
            "pca_components": pca.components_[:k].tolist(),
            "pca_dim": int(k),
            "explained_var": float(pca.explained_variance_ratio_[:k].sum()),
        }
        return Z_tr, Z_va, Z_te, meta
    elif mode == "mi":
        k = min(X_tr_s.shape[1], max(8, X_tr_s.shape[1] // 2))
        mi = mutual_info_classif(X_tr_s, y_tr, random_state=seed)
        top_idx = np.argsort(mi)[::-1][:k]
        return X_tr_s[:, top_idx], X_va_s[:, top_idx], X_te_s[:, top_idx], {"mode": "mi", "k": int(k)}
    else:
        raise ValueError(mode)


def aggregate_runs(runs: List[dict]) -> dict:
    keys = ["accuracy", "balanced_accuracy", "precision", "recall", "f1",
            "auc_roc", "pr_auc", "train_time_s", "test_eval_time_s",
            "inf_ms_batched", "inf_ms_single"]
    agg = {}
    for k in keys:
        vals = [r[k] for r in runs if k in r]
        if vals:
            agg[f"{k}_mean"] = round(float(np.mean(vals)), 4)
            agg[f"{k}_std"] = round(float(np.std(vals)), 4)
    # Sum confusion matrix counts over runs for transparent reporting
    for ck in ["tp", "tn", "fp", "fn", "norm_term_total", "norm_term_fp"]:
        vals = [r[ck] for r in runs if ck in r]
        if vals:
            agg[f"{ck}_sum"] = int(sum(vals))
            agg[f"{ck}_mean"] = round(float(np.mean(vals)), 2)
    agg["runs"] = runs
    return agg


# =============================================================================
# 5. Full Benchmark Runner
# =============================================================================
def run_benchmark(bname: str, binfo: dict, seeds: List[int]) -> dict:
    torch.set_num_threads(2)
    t_b0 = time.perf_counter()
    print(f"\n{'='*72}\nRUNNING BENCHMARK: {bname} ({binfo['full_name']}) | seeds={seeds}\n{'='*72}", flush=True)

    # Load all 4 real GROOVE configs
    config_rows: Dict[str, List[dict]] = {}
    all_rows: List[dict] = []
    config_ids = [c["id"] for c in binfo["configs"]]
    role_by_cfg = {c["id"]: c["role"] for c in binfo["configs"]}

    for cfg in binfo["configs"]:
        fpath = DATA_DIR / f"{bname}_{cfg['id']}.jsonl"
        rows = [json.loads(line) for line in open(fpath, encoding="utf-8")]
        for r in rows:
            r["config_id"] = cfg["id"]
            r["role"] = cfg["role"]
        config_rows[cfg["id"]] = rows
        all_rows.extend(rows)

    # Vocabulary built strictly from training configs (small_1, small_2, medium) so large is 100% unseen!
    train_pool_rows = [r for r in all_rows if r["role"] != "large"]
    node_vocab, edge_vocab = build_vocabularies(train_pool_rows)
    node_v2i = {k: i for i, k in enumerate(node_vocab)}
    edge_v2i = {k: i for i, k in enumerate(edge_vocab)}

    # Timed preprocessing & feature extraction across all states
    t_fe0 = time.perf_counter()
    X_gen_all, X_cyc_all, pyg_all = [], [], []
    y_all = np.array([r["label"] for r in all_rows], dtype=int)
    matches_all = np.array([r["num_matches"] for r in all_rows], dtype=np.float32).reshape(-1, 1)
    cfg_all = [r["config_id"] for r in all_rows]
    role_all = [r["role"] for r in all_rows]
    sclass_all = [r["state_class"] for r in all_rows]

    for r in all_rows:
        fg, fc = extract_features_for_state(r["graph"], node_vocab, edge_vocab, node_v2i, edge_v2i)
        X_gen_all.append(fg)
        X_cyc_all.append(fc)
        pyg_all.append(build_pyg_data(r, node_vocab, edge_vocab, node_v2i, edge_v2i))

    X_gen_all = np.stack(X_gen_all)
    X_cyc_all = np.stack(X_cyc_all)
    X_full_all = np.concatenate([X_gen_all, X_cyc_all], axis=1)
    X_leak_all = np.concatenate([X_full_all, matches_all], axis=1)
    fe_total_s = time.perf_counter() - t_fe0
    fe_ms_per_state = 1000.0 * fe_total_s / len(all_rows)
    node_dim = pyg_all[0].x.shape[1]
    edge_dim = pyg_all[0].edge_attr.shape[1]

    print(
        f"  [{bname}] Loaded {len(all_rows)} states | node_dim={node_dim}, edge_dim={edge_dim}, "
        f"feat_gen={X_gen_all.shape[1]}, feat_full={X_full_all.shape[1]} | "
        f"FE={fe_total_s:.2f}s ({fe_ms_per_state:.3f} ms/state)",
        flush=True,
    )

    # =========================================================================
    # PROTOCOL A: Stratified State-Level 70/15/15 Split (Pooled + Per-Config Breakdown)
    # =========================================================================
    state_level_runs = {m: [] for m in ["RF", "SVM", "MLP", "Pure-GNN", "SDD"]}
    per_cfg_runs = {cid: [] for cid in config_ids}
    state_level_roc_store = {m: {"y_true": [], "y_prob": []} for m in ["RF", "SVM", "MLP", "Pure-GNN", "SDD"]}

    idx_all = np.arange(len(all_rows))
    # Stratify jointly by (config_id, label) so every config & label is cleanly represented
    strat_key = np.array([f"{c}_{y}" for c, y in zip(cfg_all, y_all)])

    for seed in seeds:
        sss1 = StratifiedShuffleSplit(n_splits=1, test_size=0.30, random_state=seed)
        tr_idx, tmp_idx = next(sss1.split(idx_all, strat_key))
        sss2 = StratifiedShuffleSplit(n_splits=1, test_size=0.50, random_state=seed)
        va_rel, te_rel = next(sss2.split(tmp_idx, strat_key[tmp_idx]))
        va_idx, te_idx = tmp_idx[va_rel], tmp_idx[te_rel]

        Z_tr, Z_va, Z_te, _ = fit_transform_features(
            X_full_all[tr_idx], X_full_all[va_idx], X_full_all[te_idx], mode="pca", seed=seed
        )
        te_classes = [sclass_all[i] for i in te_idx]

        # Baselines on exact same PCA features & exact same split
        for bmodel in ["RF", "SVM", "MLP"]:
            m_res, probs = train_and_eval_baseline(
                bmodel, Z_tr, y_all[tr_idx], Z_va, y_all[va_idx], Z_te, y_all[te_idx], te_classes, seed
            )
            state_level_runs[bmodel].append(m_res)
            if seed == seeds[0]:
                state_level_roc_store[bmodel]["y_true"] = y_all[te_idx].tolist()
                state_level_roc_store[bmodel]["y_prob"] = np.round(probs, 5).tolist()

        # Pure-GNN (zero engineered features)
        pg_tr = [pyg_all[i] for i in tr_idx]
        pg_va = [pyg_all[i] for i in va_idx]
        pg_te = [pyg_all[i] for i in te_idx]
        m_pg, p_pg = train_and_eval_gnn(
            pg_tr, pg_va, pg_te, y_all[tr_idx], y_all[va_idx], y_all[te_idx],
            te_classes, node_dim, edge_dim, 0, seed
        )
        state_level_runs["Pure-GNN"].append(m_pg)
        if seed == seeds[0]:
            state_level_roc_store["Pure-GNN"]["y_true"] = y_all[te_idx].tolist()
            state_level_roc_store["Pure-GNN"]["y_prob"] = np.round(p_pg, 5).tolist()

        # Full Leak-Free SDD
        sdd_tr = attach_global_features(pg_tr, Z_tr)
        sdd_va = attach_global_features(pg_va, Z_va)
        sdd_te = attach_global_features(pg_te, Z_te)
        m_sdd, p_sdd = train_and_eval_gnn(
            sdd_tr, sdd_va, sdd_te, y_all[tr_idx], y_all[va_idx], y_all[te_idx],
            te_classes, node_dim, edge_dim, Z_tr.shape[1], seed
        )
        state_level_runs["SDD"].append(m_sdd)
        if seed == seeds[0]:
            state_level_roc_store["SDD"]["y_true"] = y_all[te_idx].tolist()
            state_level_roc_store["SDD"]["y_prob"] = np.round(p_sdd, 5).tolist()

        # Per-configuration metrics on the exact same test predictions (Table 13!)
        te_cfgs = [cfg_all[i] for i in te_idx]
        for cid in config_ids:
            mask = np.array([c == cid for c in te_cfgs])
            c_sub_classes = [te_classes[j] for j in range(len(te_classes)) if mask[j]]
            cm = compute_metrics(y_all[te_idx][mask], p_sdd[mask], m_sdd["threshold"], c_sub_classes)
            cm["inf_ms_single"] = m_sdd["inf_ms_single"]
            cm["inf_ms_batched"] = m_sdd["inf_ms_batched"]
            per_cfg_runs[cid].append(cm)

    print(
        f"  [{bname}] State-Level F1: SDD={np.mean([r['f1'] for r in state_level_runs['SDD']]):.3f}, "
        f"PureGNN={np.mean([r['f1'] for r in state_level_runs['Pure-GNN']]):.3f}, "
        f"MLP={np.mean([r['f1'] for r in state_level_runs['MLP']]):.3f}, "
        f"RF={np.mean([r['f1'] for r in state_level_runs['RF']]):.3f}, "
        f"SVM={np.mean([r['f1'] for r in state_level_runs['SVM']]):.3f}",
        flush=True,
    )

    # =========================================================================
    # PROTOCOL B: STRICT CONFIGURATION-LEVEL HOLDOUT (Unseen Large Config!)
    # Train+Val strictly on small_1 + small_2 + medium; Test strictly on large!
    # Plus Full Feature & Leakage Ablation Suite!
    # =========================================================================
    pool_idx = np.array([i for i, r in enumerate(role_all) if r != "large"])
    hold_test_idx = np.array([i for i, r in enumerate(role_all) if r == "large"])
    hold_test_classes = [sclass_all[i] for i in hold_test_idx]

    holdout_models = [
        "RF", "SVM", "MLP",
        "Pure-GNN", "SDD-NoCycle", "SDD-NoPCA", "SDD-MI", "SDD",
        "RF-LeakageDiag", "SDD-LeakageDiag",
    ]
    holdout_runs = {m: [] for m in holdout_models}
    holdout_roc_store = {m: {"y_true": [], "y_prob": []} for m in ["RF", "SVM", "MLP", "Pure-GNN", "SDD-NoCycle", "SDD"]}

    # Also 2-stage holdout: Train={small_1, small_2} -> Test={medium} & Test={large}
    stage2_pool_idx = np.array([i for i, r in enumerate(role_all) if r in ("small_1", "small_2")])
    stage2_med_idx = np.array([i for i, r in enumerate(role_all) if r == "medium"])
    stage2_runs = {"SDD_med": [], "SDD_large": [], "RF_med": [], "RF_large": [], "MLP_med": [], "MLP_large": []}

    for seed in seeds:
        sss = StratifiedShuffleSplit(n_splits=1, test_size=0.20, random_state=seed)
        tr_rel, va_rel = next(sss.split(pool_idx, y_all[pool_idx]))
        tr_idx, va_idx = pool_idx[tr_rel], pool_idx[va_rel]

        # Standard leak-free PCA features (Group A + Group B, NO rule counts)
        Z_tr, Z_va, Z_te, pca_meta = fit_transform_features(
            X_full_all[tr_idx], X_full_all[va_idx], X_full_all[hold_test_idx], mode="pca", seed=seed
        )

        # Baselines on strict holdout
        for bmodel in ["RF", "SVM", "MLP"]:
            m_res, probs = train_and_eval_baseline(
                bmodel, Z_tr, y_all[tr_idx], Z_va, y_all[va_idx], Z_te, y_all[hold_test_idx], hold_test_classes, seed
            )
            holdout_runs[bmodel].append(m_res)
            if seed == seeds[0]:
                holdout_roc_store[bmodel]["y_true"] = y_all[hold_test_idx].tolist()
                holdout_roc_store[bmodel]["y_prob"] = np.round(probs, 5).tolist()

        pg_tr = [pyg_all[i] for i in tr_idx]
        pg_va = [pyg_all[i] for i in va_idx]
        pg_te = [pyg_all[i] for i in hold_test_idx]

        # 1) Pure-GNN (zero engineered features)
        m_pg, p_pg = train_and_eval_gnn(
            pg_tr, pg_va, pg_te, y_all[tr_idx], y_all[va_idx], y_all[hold_test_idx],
            hold_test_classes, node_dim, edge_dim, 0, seed
        )
        holdout_runs["Pure-GNN"].append(m_pg)
        if seed == seeds[0]:
            holdout_roc_store["Pure-GNN"]["y_true"] = y_all[hold_test_idx].tolist()
            holdout_roc_store["Pure-GNN"]["y_prob"] = np.round(p_pg, 5).tolist()

        # 2) SDD-NoCycle, 3) SDD-NoPCA, 4) SDD-MI (3-seed ablations across seeds[:3])
        if seed in seeds[:3]:
            Zg_tr, Zg_va, Zg_te, _ = fit_transform_features(
                X_gen_all[tr_idx], X_gen_all[va_idx], X_gen_all[hold_test_idx], mode="pca", seed=seed
            )
            m_nc, p_nc = train_and_eval_gnn(
                attach_global_features(pg_tr, Zg_tr),
                attach_global_features(pg_va, Zg_va),
                attach_global_features(pg_te, Zg_te),
                y_all[tr_idx], y_all[va_idx], y_all[hold_test_idx],
                hold_test_classes, node_dim, edge_dim, Zg_tr.shape[1], seed
            )
            holdout_runs["SDD-NoCycle"].append(m_nc)
            if seed == seeds[0]:
                holdout_roc_store["SDD-NoCycle"]["y_true"] = y_all[hold_test_idx].tolist()
                holdout_roc_store["SDD-NoCycle"]["y_prob"] = np.round(p_nc, 5).tolist()

            # 3) SDD-NoPCA (full leak-free features, scaled only, no PCA)
            Xn_tr, Xn_va, Xn_te, _ = fit_transform_features(
                X_full_all[tr_idx], X_full_all[va_idx], X_full_all[hold_test_idx], mode="none", seed=seed
            )
            m_np, _ = train_and_eval_gnn(
                attach_global_features(pg_tr, Xn_tr),
                attach_global_features(pg_va, Xn_va),
                attach_global_features(pg_te, Xn_te),
                y_all[tr_idx], y_all[va_idx], y_all[hold_test_idx],
                hold_test_classes, node_dim, edge_dim, Xn_tr.shape[1], seed
            )
            holdout_runs["SDD-NoPCA"].append(m_np)

            # 4) SDD-MI (Mutual-Information feature selection)
            Xm_tr, Xm_va, Xm_te, _ = fit_transform_features(
                X_full_all[tr_idx], X_full_all[va_idx], X_full_all[hold_test_idx],
                mode="mi", y_tr=y_all[tr_idx], seed=seed
            )
            m_mi, _ = train_and_eval_gnn(
                attach_global_features(pg_tr, Xm_tr),
                attach_global_features(pg_va, Xm_va),
                attach_global_features(pg_te, Xm_te),
                y_all[tr_idx], y_all[va_idx], y_all[hold_test_idx],
                hold_test_classes, node_dim, edge_dim, Xm_tr.shape[1], seed
            )
            holdout_runs["SDD-MI"].append(m_mi)

        # 5) Full Leak-Free SDD (and save checkpoint for seed 42..999 for Guided Search!)
        ckpt_path = MODEL_DIR / f"{bname}_sdd_holdout_seed{seed}.pt"
        ckpt_meta = {
            "benchmark": bname,
            "node_vocab": node_vocab,
            "edge_vocab": edge_vocab,
            "pca_meta": pca_meta,
        }
        m_sdd, p_sdd = train_and_eval_gnn(
            attach_global_features(pg_tr, Z_tr),
            attach_global_features(pg_va, Z_va),
            attach_global_features(pg_te, Z_te),
            y_all[tr_idx], y_all[va_idx], y_all[hold_test_idx],
            hold_test_classes, node_dim, edge_dim, Z_tr.shape[1], seed,
            save_checkpoint_path=ckpt_path,
            checkpoint_meta=ckpt_meta,
        )
        holdout_runs["SDD"].append(m_sdd)
        if seed == seeds[0]:
            holdout_roc_store["SDD"]["y_true"] = y_all[hold_test_idx].tolist()
            holdout_roc_store["SDD"]["y_prob"] = np.round(p_sdd, 5).tolist()

        # 6) Leakage Diagnostic (+num_applicable_rules) — run on seed[0] & seed[1] (or all seeds for RF)
        Zl_tr, Zl_va, Zl_te, _ = fit_transform_features(
            X_leak_all[tr_idx], X_leak_all[va_idx], X_leak_all[hold_test_idx], mode="none", seed=seed
        )
        m_rf_lk, _ = train_and_eval_baseline(
            "RF", Zl_tr, y_all[tr_idx], Zl_va, y_all[va_idx], Zl_te, y_all[hold_test_idx], hold_test_classes, seed
        )
        holdout_runs["RF-LeakageDiag"].append(m_rf_lk)
        if seed == seeds[0]:
            m_sdd_lk, _ = train_and_eval_gnn(
                attach_global_features(pg_tr, Zl_tr),
                attach_global_features(pg_va, Zl_va),
                attach_global_features(pg_te, Zl_te),
                y_all[tr_idx], y_all[va_idx], y_all[hold_test_idx],
                hold_test_classes, node_dim, edge_dim, Zl_tr.shape[1], seed
            )
            holdout_runs["SDD-LeakageDiag"].append(m_sdd_lk)

        # 7) 2-Stage Out-of-Scale Holdout (Train={small_1, small_2} -> Test={medium} and {large})
        if seed in seeds[:3]:
            sss2s = StratifiedShuffleSplit(n_splits=1, test_size=0.20, random_state=seed)
            s2_tr_r, s2_va_r = next(sss2s.split(stage2_pool_idx, y_all[stage2_pool_idx]))
            s2_tr, s2_va = stage2_pool_idx[s2_tr_r], stage2_pool_idx[s2_va_r]
            scaler2 = StandardScaler()
            Xtr2 = scaler2.fit_transform(X_full_all[s2_tr])
            Xva2 = scaler2.transform(X_full_all[s2_va])
            Xmed2 = scaler2.transform(X_full_all[stage2_med_idx])
            Xlrg2 = scaler2.transform(X_full_all[hold_test_idx])
            pca2 = PCA(n_components=HPARAMS["pca_variance"], svd_solver="full", random_state=seed)
            Ztr2 = pca2.fit_transform(Xtr2)
            k2 = min(Ztr2.shape[1], HPARAMS["pca_max_dim"])
            Ztr2, Zva2 = Ztr2[:, :k2], pca2.transform(Xva2)[:, :k2]
            Zmed2, Zlrg2 = pca2.transform(Xmed2)[:, :k2], pca2.transform(Xlrg2)[:, :k2]

            # Evaluate RF & MLP on unseen medium and large
            for bn, prefix in [("RF", "RF"), ("MLP", "MLP")]:
                rm, _ = train_and_eval_baseline(bn, Ztr2, y_all[s2_tr], Zva2, y_all[s2_va], Zmed2, y_all[stage2_med_idx], [sclass_all[i] for i in stage2_med_idx], seed)
                rl, _ = train_and_eval_baseline(bn, Ztr2, y_all[s2_tr], Zva2, y_all[s2_va], Zlrg2, y_all[hold_test_idx], hold_test_classes, seed)
                stage2_runs[f"{prefix}_med"].append(rm)
                stage2_runs[f"{prefix}_large"].append(rl)

            # Train SDD once on {small_1, small_2}, evaluate on both unseen medium and unseen large
            tmp_ckpt = MODEL_DIR / f"_tmp_{bname}_s2_{seed}.pt"
            rm_sdd, _ = train_and_eval_gnn(
                attach_global_features([pyg_all[i] for i in s2_tr], Ztr2),
                attach_global_features([pyg_all[i] for i in s2_va], Zva2),
                attach_global_features([pyg_all[i] for i in stage2_med_idx], Zmed2),
                y_all[s2_tr], y_all[s2_va], y_all[stage2_med_idx],
                [sclass_all[i] for i in stage2_med_idx], node_dim, edge_dim, k2, seed,
                save_checkpoint_path=tmp_ckpt,
            )
            # Load same model to test on unseen large
            ck = torch.load(tmp_ckpt, weights_only=False)
            m2 = SDDGATv2(node_dim, edge_dim, k2, HPARAMS["gnn_hidden"], HPARAMS["gnn_layers"], HPARAMS["gnn_heads"], HPARAMS["gnn_dropout"], HPARAMS["pca_proj_dim"])
            m2.load_state_dict(ck["state_dict"]); m2.eval()
            lrg_loader = DataLoader(attach_global_features([pyg_all[i] for i in hold_test_idx], Zlrg2), batch_size=128)
            p_lrg = np.concatenate([torch.sigmoid(m2(b)).detach().numpy() for b in lrg_loader])
            rl_sdd = compute_metrics(y_all[hold_test_idx], p_lrg, ck["threshold"], hold_test_classes)
            stage2_runs["SDD_med"].append(rm_sdd)
            stage2_runs["SDD_large"].append(rl_sdd)
            tmp_ckpt.unlink(missing_ok=True)

    print(
        f"  [{bname}] STRICT HOLDOUT (unseen {config_ids[-1]}) F1: "
        f"SDD={np.mean([r['f1'] for r in holdout_runs['SDD']]):.3f}, "
        f"PureGNN={np.mean([r['f1'] for r in holdout_runs['Pure-GNN']]):.3f}, "
        f"NoCycle={np.mean([r['f1'] for r in holdout_runs['SDD-NoCycle']]):.3f}, "
        f"MLP={np.mean([r['f1'] for r in holdout_runs['MLP']]):.3f}, "
        f"RF={np.mean([r['f1'] for r in holdout_runs['RF']]):.3f}, "
        f"SVM={np.mean([r['f1'] for r in holdout_runs['SVM']]):.3f} | "
        f"LeakDiag(RF)={np.mean([r['f1'] for r in holdout_runs['RF-LeakageDiag']]):.3f}",
        flush=True,
    )

    rss_mb = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
    bench_out = {
        "benchmark": bname,
        "full_name": binfo["full_name"],
        "configs": config_ids,
        "holdout_test_config": config_ids[-1],
        "seeds": seeds,
        "node_dim": node_dim,
        "edge_dim": edge_dim,
        "feat_generic_dim": int(X_gen_all.shape[1]),
        "feat_full_dim": int(X_full_all.shape[1]),
        "fe_total_s": round(fe_total_s, 3),
        "fe_ms_per_state": round(fe_ms_per_state, 4),
        "peak_rss_mb": round(rss_mb, 1),
        "wall_time_s": round(time.perf_counter() - t_b0, 2),
        "state_level": {m: aggregate_runs(r) for m, r in state_level_runs.items()},
        "per_config_state_level": {cid: aggregate_runs(r) for cid, r in per_cfg_runs.items()},
        "config_holdout": {m: aggregate_runs(r) for m, r in holdout_runs.items()},
        "stage2_holdout": {k: aggregate_runs(v) for k, v in stage2_runs.items()},
        "roc_state_level": state_level_roc_store,
        "roc_config_holdout": holdout_roc_store,
    }
    out_file = OUT_DIR / f"exp_{bname}.json"
    out_file.write_text(json.dumps(bench_out, indent=2), encoding="utf-8")
    print(f"  [{bname}] Saved {out_file} in {bench_out['wall_time_s']}s", flush=True)
    return bench_out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--benchmarks", nargs="+", default=None)
    parser.add_argument("--seeds", nargs="+", type=int, default=SEEDS)
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    bnames = args.benchmarks or list(manifest.keys())

    for b in bnames:
        run_benchmark(b, manifest[b], args.seeds)


if __name__ == "__main__":
    main()
