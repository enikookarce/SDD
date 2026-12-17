# Supplementary material — SOCO-D-25-02587

Scalable Deadlock Detection in Distributed Systems via Graph Transformation and Deep Learning
(*Soft Computing*, Springer)

This package contains every artefact needed to inspect or re-run the experiments reported in the
manuscript.

## 1. `benchmarks_sdd/` — GROOVE models

Nine benchmarks plus the extra-large stress-test grammar:

| Benchmark | Directory | Rule files (`.gpr`) | Start graphs (`.gst`) |
|---|---|---|---|
| Dining Philosophers | `DPH/` | 5 | 4 |
| Dining Philosophers (stress test) | `DPH_Classic/` | 5 | 5 |
| Shopping / Supermarket | `SHP/` | 4 | 4 |
| Process Life Cycle | `PLC/` | 5 | 6 |
| Travel Agency | `TA/` | 4 | 4 |
| Firewalls | `FIR/` | 5 | 4 |
| Railway Switching | `RSC/` | 4 | 4 |
| Bounded Retransmission | `BRP/` | 5 | 4 |
| Bug Tracking | `BTS/` | 5 | 4 |
| Avionics Triplex | `ATSV/` | 4 | 4 |

Totals: **46 `.gpr` rule files, 43 `.gst` start graphs, 10 `.properties` files**, plus
`manifest.json`, which maps every configuration identifier used in the paper (`dph_6p` …
`atsv_14ch`) to its grammar and start graph.

Each benchmark defines four scales (6, 8, 10 and 14 entities, except PLC/SHP where the
configuration names differ), giving the 36 configurations and the 90,000 labelled states used in
the paper.

## 2. `results/`

- `dataset_summary.json` — per-configuration state counts, deadlock counts (1,612 deadlocks,
  1.79%), depth limits and the stratified 70/15/15 split sizes.
- `master_summary.json` — all aggregated metrics for every model, benchmark and configuration, and
  for the five seeds 42, 123, 456, 789, 999. Every number in the manuscript's tables is derived
  from this file.
- `tables_verified.txt` — the same values in tabular form, for direct comparison with the
  manuscript tables.

## 3. `code/`

- `groove_parser.py` — GROOVE grammar parser and rule-driven state-space explorer: it matches
  the real `.gpr` rules against the `.gst` start graphs and labels a terminal state as a genuine
  deadlock only when it is not a normal-termination state (`S_deadlock = S_term \ S_norm`); no
  state or label is generated randomly.
- `graph_reduction.py` — node pruning, isomorphism removal and canonical labelling.
- `feature_extractor.py` — leak-free host-graph descriptor (node/edge counts, cycle statistics,
  density, in/out-degree statistics, SCC/WCC counts, label counts).
- `dataset.py` — state-space assembly and the stratified and configuration-level splits.
- `model.py` — GATv2 encoder (3 layers, 4 heads, hidden 64), global mean+max pooling, optional
  PCA branch fitted on the training split, and the fusion head.
- `baselines.py` — Random Forest, SVM and MLP baselines with the settings of Table 6.
- `guided_search.py` — score-guided counterexample search used in Tables 12 and 15.
- `sdd_pipeline.py` — end-to-end driver: generation, labelling, encoding, training, evaluation.

## 4. Reproducing a run

1. Install GROOVE 7.5.3 and Python 3.10+ with `torch`, `torch-geometric`, `scikit-learn`,
   `numpy`, `pandas`.
2. Generate state spaces for a benchmark, e.g.
   `python -m simulation.sdd_pipeline --benchmark DPH --seeds 42 123 456 789 999`.
3. Aggregate: `python -m simulation.aggregate_results`, which rewrites `results/master_summary.json`
   and `results/tables_verified.txt`.

All experiments were run on a single machine with an AMD Ryzen 9 5950X, 64 GB RAM and no GPU;
seeds are fixed, so the split and the initialisation are deterministic.

## 5. Notes on provenance

- Counterexample lengths for TPMC, LBN and LDM are **not** produced by this package: they are the
  values reported by Pira et al. (2022) and are reproduced in Table 14 only for length comparison.
- IDA* is our own implementation (`guided_search.py`, variant `ida_star`), run offline on the
  recorded 2,500-state graphs.
- GA and PSO are our implementations in `baselines.py`; all timings in Tables 12 and 15 come from
  those runs.
