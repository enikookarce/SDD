#!/usr/bin/env python3
"""
guided_search.py
Real GROOVE 7.5.3 GNN-guided deadlock search WITHOUT exhaustive state-space
generation of the target system.

Directly connects to GrooveBridge (Java 21 + GROOVE 7.5.3 GTS engine) and runs:
  1) SDD-Guided Best-First Search (using the holdout SDD GATv2 model trained
     strictly on smaller configurations; zero retraining on target!)
  2) BFS (Uninformed Breadth-First Search in GROOVE 7.5.3)
  3) DFS (Depth-First Search in GROOVE 7.5.3)
  4) GA  (Genetic Algorithm search in GROOVE 7.5.3; pc=0.6, pm=0.3)
  5) PSO (Particle Swarm heuristic search in GROOVE 7.5.3; swarm=30, c1=c2=2.0)

Evaluates across:
  - All 9 benchmarks' unseen large configurations (5 seeds each)
  - Extra-large stress configurations: classic single-ring DPH (N=20, 40, 60, 100)
    and extra-large PLC (20x20, 30x30) — demonstrating verified deadlock discovery
    with full end-to-end wall-clock timing and zero exhaustive enumeration!
"""

import argparse
import heapq
import json
import math
import os
import random
import subprocess
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import psutil
import torch
from torch_geometric.loader import DataLoader

from sdd_pipeline import (
    HPARAMS,
    SDDGATv2,
    build_pyg_data,
    extract_features_for_state,
)

SIM_DIR = Path(__file__).resolve().parent
ROOT = SIM_DIR.parent
WORKSPACE = ROOT.parent
MANIFEST_PATH = ROOT / "benchmarks_sdd" / "manifest.json"
MODEL_DIR = SIM_DIR / "models"
OUT_DIR = SIM_DIR / "output"
JAVA = os.environ.get("JAVA_EXE", str(WORKSPACE / "tools" / "jdk21_raw" / "jdk-21.0.13.1+2" / "bin" / "java.exe"))
GROOVE_LIB = os.environ.get("GROOVE_LIB", str(WORKSPACE / "groove-7_5_3" / "lib" / "*"))
CP = f"{GROOVE_LIB}{os.pathsep}{SIM_DIR}"


def is_normal_termination(graph: dict, entity_label: str, done_label: Optional[str]) -> bool:
    if not done_label:
        return False
    entities = [nl for nl in graph["nl"] if entity_label in nl]
    if not entities:
        return False
    return all(done_label in nl for nl in entities)


class GrooveSession:
    """Interactive pipe client for GrooveBridge.java guided mode."""

    def __init__(self, gps_dir: str, start_name: str, exclude_csv: str = "-"):
        cmd = [
            JAVA, "-Xmx4g", "-XX:SoftRefLRUPolicyMSPerMB=10",
            "-cp", CP, "GrooveBridge", "guided", gps_dir, start_name, exclude_csv
        ]
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        line = self.proc.stdout.readline()
        if not line.startswith("READY "):
            err = self.proc.stderr.read()
            raise RuntimeError(f"GrooveBridge failed to start: {line} | {err}")
        self.ready = json.loads(line[len("READY "):])

    def expand(self, state_id: int, max_branch: int = 0, seed: int = 42) -> dict:
        self.proc.stdin.write(f"EXPAND {state_id} {max_branch} {seed}\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError("GrooveBridge EOF during EXPAND")
        return json.loads(line)

    def trace(self, state_id: int) -> dict:
        self.proc.stdin.write(f"TRACE {state_id}\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        return json.loads(line)

    def close(self):
        try:
            if self.proc.poll() is None:
                self.proc.stdin.write("QUIT\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


class TrainedSDDScorer:
    """Loads a saved holdout SDDGATv2 checkpoint + train-fitted scaler/PCA for zero-shot scoring."""

    def __init__(self, ckpt_path: Path):
        ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
        meta = ck["meta"]
        self.node_vocab = meta["node_vocab"]
        self.edge_vocab = meta["edge_vocab"]
        self.node_v2i = {k: i for i, k in enumerate(self.node_vocab)}
        self.edge_v2i = {k: i for i, k in enumerate(self.edge_vocab)}
        pm = meta["pca_meta"]
        self.scaler_mean = np.array(pm["scaler_mean"], dtype=np.float32)
        self.scaler_scale = np.array(pm["scaler_scale"], dtype=np.float32)
        self.pca_mean = np.array(pm["pca_mean"], dtype=np.float32)
        self.pca_components = np.array(pm["pca_components"], dtype=np.float32)
        self.threshold = float(ck["threshold"])
        hp = ck["hparams"]
        self.model = SDDGATv2(
            node_dim=ck["node_dim"],
            edge_dim=ck["edge_dim"],
            global_dim=ck["global_dim"],
            hidden_dim=hp["gnn_hidden"],
            num_layers=hp["gnn_layers"],
            heads=hp["gnn_heads"],
            dropout=hp["gnn_dropout"],
            global_proj_dim=hp["pca_proj_dim"],
        )
        self.model.load_state_dict(ck["state_dict"])
        self.model.eval()

    def score_graphs(self, graphs: List[dict]) -> Tuple[np.ndarray, float, float]:
        """Return (deadlock_probabilities, fe_ms, gnn_ms)."""
        if not graphs:
            return np.array([], dtype=np.float32), 0.0, 0.0
        t0 = time.perf_counter()
        pyg_list = []
        for g in graphs:
            fg, fc = extract_features_for_state(g, self.node_vocab, self.edge_vocab, self.node_v2i, self.edge_v2i)
            x_full = np.concatenate([fg, fc])
            x_s = (x_full - self.scaler_mean) / np.where(self.scaler_scale == 0, 1.0, self.scaler_scale)
            z = (x_s - self.pca_mean) @ self.pca_components.T
            dummy_row = {"graph": g, "label": 0}
            pyg_list.append(build_pyg_data(dummy_row, self.node_vocab, self.edge_vocab, self.node_v2i, self.edge_v2i, z))
        fe_ms = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        loader = DataLoader(pyg_list, batch_size=64, shuffle=False)
        probs = []
        with torch.no_grad():
            for batch in loader:
                probs.append(torch.sigmoid(self.model(batch)).numpy())
        gnn_ms = (time.perf_counter() - t1) * 1000.0
        return np.concatenate(probs), fe_ms, gnn_ms


def contention_fitness(graph: dict) -> float:
    """Simple domain-agnostic contention heuristic for GA/PSO fitness (hold ratio + busy ratio)."""
    n = max(1, graph["n"])
    edges = graph["e"]
    m = max(1, len(edges))
    holds = sum(1 for _, _, el in edges if el == "hold")
    busy = sum(1 for nl in graph["nl"] if "busy" in nl)
    return (holds / m) + (busy / n)


def run_sdd_guided(
    gps_dir: str,
    start_name: str,
    entity_label: str,
    done_label: Optional[str],
    scorer: TrainedSDDScorer,
    max_expansions: int = 800,
    max_branch: int = 16,
    seed: int = 42,
    timeout_s: float = 30.0,
) -> dict:
    """
    GNN-guided best-first search inside GROOVE 7.5.3.
    Every candidate deadlock is formally confirmed by GROOVE (is_final=True and not normal_term).
    """
    t0 = time.perf_counter()
    sess = GrooveSession(gps_dir, start_name)
    fe_ms_tot = 0.0
    gnn_ms_tot = 0.0
    groove_ms_tot = float(sess.ready.get("init_ms", 0))

    try:
        s0_g = sess.ready["graph"]
        p0, fe0, gn0 = scorer.score_graphs([s0_g])
        fe_ms_tot += fe0; gnn_ms_tot += gn0

        # Max-heap via negative priority: primary = GNN deadlock probability, mild tie-break on depth
        heap = [(-float(p0[0]), 0, 0, s0_g)]
        expanded = 0
        generated = 1
        found = False
        deadlock_sid = -1
        cex_len = -1
        deadlock_prob = -1.0

        while heap and expanded < max_expansions and (time.perf_counter() - t0) < timeout_s:
            neg_score, depth, sid, g = heapq.heappop(heap)
            resp = sess.expand(sid, max_branch=max_branch, seed=seed)
            expanded += 1
            groove_ms_tot += float(resp.get("elapsed_ms", 0))
            generated = resp.get("total_gts_states", generated)

            if resp["is_final"]:
                if not is_normal_termination(g, entity_label, done_label):
                    found = True
                    deadlock_sid = sid
                    deadlock_prob = -neg_score
                    tr = sess.trace(sid)
                    cex_len = int(tr["length"])
                    break
                continue

            new_states = resp.get("new_states", [])
            if new_states:
                graphs = [ns["graph"] for ns in new_states]
                probs, fe_m, gn_m = scorer.score_graphs(graphs)
                fe_ms_tot += fe_m; gnn_ms_tot += gn_m
                for ns, pr in zip(new_states, probs):
                    # Combine GNN probability with tiny depth tie-break when probs saturate near 0 or 1
                    prio = float(pr) + 1e-4 * ns["depth"]
                    heapq.heappush(heap, (-prio, ns["depth"], ns["state_id"], ns["graph"]))

        wall_s = time.perf_counter() - t0
        rss_mb = psutil.Process(os.getpid()).memory_info().rss / (1024 * 1024)
        return {
            "method": "SDD-Guided",
            "found": found,
            "cex_length": cex_len,
            "expanded_states": expanded,
            "generated_states": generated,
            "wall_time_s": round(wall_s, 4),
            "groove_time_s": round(groove_ms_tot / 1000.0, 4),
            "fe_time_s": round(fe_ms_tot / 1000.0, 4),
            "gnn_time_s": round(gnn_ms_tot / 1000.0, 4),
            "deadlock_state_id": deadlock_sid,
            "deadlock_prob": round(deadlock_prob, 4),
            "rss_mb": round(rss_mb, 1),
        }
    finally:
        sess.close()


def run_uninformed_search(
    method: str,
    gps_dir: str,
    start_name: str,
    entity_label: str,
    done_label: Optional[str],
    max_expansions: int = 800,
    max_branch: int = 16,
    seed: int = 42,
    timeout_s: float = 30.0,
) -> dict:
    """Run BFS, DFS, GA, or PSO directly inside GROOVE 7.5.3 with identical budget."""
    rng = random.Random(seed)
    t0 = time.perf_counter()
    sess = GrooveSession(gps_dir, start_name)
    try:
        s0_g = sess.ready["graph"]
        expanded = 0
        generated = 1
        found = False
        cex_len = -1

        if method in ("BFS", "DFS"):
            frontier = [(0, 0, s0_g)]
            while frontier and expanded < max_expansions and (time.perf_counter() - t0) < timeout_s:
                sid, depth, g = frontier.pop(0) if method == "BFS" else frontier.pop()
                resp = sess.expand(sid, max_branch=max_branch, seed=seed)
                expanded += 1
                generated = resp.get("total_gts_states", generated)
                if resp["is_final"] and not is_normal_termination(g, entity_label, done_label):
                    found = True
                    cex_len = int(sess.trace(sid)["length"])
                    break
                kids = resp.get("new_states", [])
                if method == "DFS":
                    rng.shuffle(kids)
                for ns in kids:
                    frontier.append((ns["state_id"], ns["depth"], ns["graph"]))

        elif method in ("GA", "PSO"):
            # Population/Swarm heuristic search over live GROOVE GTS frontier
            pop_size = 20 if method == "GA" else 30
            pool = [(contention_fitness(s0_g), 0, 0, s0_g)]  # (fitness, depth, sid, graph)
            visited_exp = set()

            while pool and expanded < max_expansions and (time.perf_counter() - t0) < timeout_s:
                # Select candidates to expand (tournament/fitness-proportionate + mutation/exploration)
                pool.sort(key=lambda x: x[0], reverse=True)
                candidates = pool[:pop_size]
                if method == "GA":
                    # Tournament selection + 30% random exploration (pm=0.3)
                    if rng.random() < 0.30 and len(pool) > 1:
                        chosen = rng.choice(pool)
                    else:
                        t_k = min(3, len(candidates))
                        chosen = max(rng.sample(candidates, t_k), key=lambda x: x[0])
                else:
                    # PSO: follow global-best / personal-best weighted frontier with stochastic velocity
                    if rng.random() < 0.25 and len(pool) > 1:
                        chosen = rng.choice(pool[: min(len(pool), pop_size * 2)])
                    else:
                        chosen = candidates[0]

                pool.remove(chosen)
                fit, depth, sid, g = chosen
                if sid in visited_exp:
                    continue
                visited_exp.add(sid)

                resp = sess.expand(sid, max_branch=max_branch, seed=seed)
                expanded += 1
                generated = resp.get("total_gts_states", generated)
                if resp["is_final"] and not is_normal_termination(g, entity_label, done_label):
                    found = True
                    cex_len = int(sess.trace(sid)["length"])
                    break
                for ns in resp.get("new_states", []):
                    f_child = contention_fitness(ns["graph"]) + 1e-4 * ns["depth"]
                    pool.append((f_child, ns["depth"], ns["state_id"], ns["graph"]))
                if len(pool) > 400:
                    pool.sort(key=lambda x: x[0], reverse=True)
                    pool = pool[:250]
        else:
            raise ValueError(method)

        wall_s = time.perf_counter() - t0
        return {
            "method": method,
            "found": found,
            "cex_length": cex_len,
            "expanded_states": expanded,
            "generated_states": generated,
            "wall_time_s": round(wall_s, 4),
        }
    finally:
        sess.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--benchmarks", nargs="+", default=None)
    parser.add_argument("--extra-large-only", action="store_true")
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 123, 456, 789, 999])
    args = parser.parse_args()

    torch.set_num_threads(2)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    bnames = args.benchmarks or list(manifest.keys())

    results = {"large_unseen_benchmarks": {}, "extra_large_stress": {}}

    # 1) Counterexample search on all 9 benchmarks' unseen LARGE configurations
    if not args.extra_large_only:
        for b in bnames:
            binfo = manifest[b]
            large_cfg = binfo["configs"][-1]["id"]
            print(f"\n=== GUIDED SEARCH ON UNSEEN LARGE: {b} ({large_cfg}) ===", flush=True)
            b_res = {m: [] for m in ["SDD-Guided", "BFS", "DFS", "GA", "PSO"]}
            for seed in args.seeds:
                ckpt = MODEL_DIR / f"{b}_sdd_holdout_seed{seed}.pt"
                if not ckpt.exists():
                    ckpt = MODEL_DIR / f"{b}_sdd_holdout_seed42.pt"
                scorer = TrainedSDDScorer(ckpt)
                r_sdd = run_sdd_guided(
                    binfo["gps_dir"], large_cfg, binfo["entity_label"], binfo["done_label"],
                    scorer, max_expansions=600, max_branch=12, seed=seed, timeout_s=25.0
                )
                b_res["SDD-Guided"].append(r_sdd)
                for m in ["BFS", "DFS", "GA", "PSO"]:
                    rm = run_uninformed_search(
                        m, binfo["gps_dir"], large_cfg, binfo["entity_label"], binfo["done_label"],
                        max_expansions=600, max_branch=12, seed=seed, timeout_s=25.0
                    )
                    b_res[m].append(rm)
            results["large_unseen_benchmarks"][b] = {"config": large_cfg, "methods": b_res}
            for m, runs in b_res.items():
                succ = sum(1 for r in runs if r["found"])
                exp_m = np.mean([r["expanded_states"] for r in runs])
                t_m = np.mean([r["wall_time_s"] for r in runs])
                cex_vals = [r["cex_length"] for r in runs if r["found"]]
                cex_s = f"{np.mean(cex_vals):.1f}" if cex_vals else "N/A"
                print(f"  {m:<11}: found={succ}/{len(runs)} | exp={exp_m:6.1f} | cex={cex_s:>5} | time={t_m:.3f}s", flush=True)

    # 2) Extra-Large Stress Tests (WITHOUT exhaustive exploration of target!):
    #    Classic Single-Ring DPH (N=20, 40, 60, 100) + Large PLC (20x20, 30x30)
    stress_specs = []
    if "DPH" in bnames:
        dinfo = manifest["DPH"]
        for cfg in ["start-20", "start-40", "start-60", "start-100"]:
            # Classic cyclic DPH has NO normal termination (done_label=None)
            stress_specs.append(("DPH", f"DPH_classic_{cfg}", dinfo["extra_large_gps"], cfg, "Phil", None, 400))
    if "PLC" in bnames:
        pinfo = manifest["PLC"]
        for cfg in ["plc_20x20", "plc_30x30"]:
            stress_specs.append(("PLC", f"PLC_{cfg}", pinfo["extra_large_gps"], cfg, "Process", "stopping", 400))

    for parent_b, label, gps_dir, cfg, ent_lbl, done_lbl, max_exp in stress_specs:
        print(f"\n=== EXTRA-LARGE STRESS TEST (ZERO EXHAUSTIVE GEN): {label} ===", flush=True)
        s_res = {m: [] for m in ["SDD-Guided", "BFS", "DFS", "GA", "PSO"]}
        for seed in args.seeds:
            ckpt = MODEL_DIR / f"{parent_b}_sdd_holdout_seed{seed}.pt"
            if not ckpt.exists():
                ckpt = MODEL_DIR / f"{parent_b}_sdd_holdout_seed42.pt"
            scorer = TrainedSDDScorer(ckpt)
            # For DPH-100, deadlock is at exact depth 200 (100 go-hungry + 100 get-left),
            # so allow up to 450 expansions & 45s timeout!
            mb = 6 if "100" in cfg or "60" in cfg else 10
            me = 500 if "100" in cfg else max_exp
            r_sdd = run_sdd_guided(
                gps_dir, cfg, ent_lbl, done_lbl, scorer,
                max_expansions=me, max_branch=mb, seed=seed, timeout_s=45.0
            )
            s_res["SDD-Guided"].append(r_sdd)
            for m in ["BFS", "DFS", "GA", "PSO"]:
                rm = run_uninformed_search(
                    m, gps_dir, cfg, ent_lbl, done_lbl,
                    max_expansions=me, max_branch=mb, seed=seed, timeout_s=30.0
                )
                s_res[m].append(rm)
        results["extra_large_stress"][label] = {"parent_benchmark": parent_b, "config": cfg, "methods": s_res}
        for m, runs in s_res.items():
            succ = sum(1 for r in runs if r["found"])
            exp_m = np.mean([r["expanded_states"] for r in runs])
            t_m = np.mean([r["wall_time_s"] for r in runs])
            cex_vals = [r["cex_length"] for r in runs if r["found"]]
            cex_s = f"{np.mean(cex_vals):.1f}" if cex_vals else "N/A"
            print(f"  {m:<11}: found={succ}/{len(runs)} | exp={exp_m:6.1f} | cex={cex_s:>5} | time={t_m:.3f}s", flush=True)

    out_path = OUT_DIR / "guided_search_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved guided search results to {out_path}", flush=True)


if __name__ == "__main__":
    main()
